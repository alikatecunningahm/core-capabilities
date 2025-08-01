# imports #
from app import JCC_App
from utils.data_cleaning.general.deduplicate_titles import *
from utils.data_cleaning.general.update_scan import *
from utils.data_cleaning.general.create_master_index import *
from utils.data_cleaning.general.sponsor_standardization import standardize_sponsors
from utils.data_cleaning.author_network.cap_author_network import CapAuthors
from utils.data_cleaning.taxonomy.rag_mapper import taxonomy_mapping_pipeline
from utils.data_cleaning.taxonomy.utils.tech_keywords import *
from datetime import datetime
import pandas as pd
import requests
import logging
import json


class UpdateCap:

    def __init__(self
        ,jcc_app
        ,source
    ):

        self.jcc_app = jcc_app
        self.source = source
        self.cap_endpoint = "https://soasw.jpl.nasa.gov:443/imrportal/capawards_v1"

    @staticmethod
    def get_endpoint(endpoint):
        r = requests.get(endpoint,verify=False)
        data = r.json()['data']
        df = pd.json_normalize(data)

        return df

    def _lookup_table(self,df):

        '''
        Store raw data in lookup table
        '''

        # Do not include columns that are in master table / doc text table (w/ exception of PK)
        lookup_exclusions = self.jcc_app.master_cols + ['uuid_text']
        lookup_exclusions.remove('master_index')

        lookup_columns = [col for col in df.columns if col not in lookup_exclusions]
            
        lookup = df[lookup_columns].astype('str')

        return lookup

    def _update_scan(self,df):

        '''
        Apply logic for update settings
        '''

        df = scan_new_rows(jcc_app=self.jcc_app
            ,source=self.source
            ,df=df
            ,con=self.jcc_app.rds_connection)

        return df

    def _standardize(self):

        """
        Standardize column names + proposal title format, create unique proposal ID (master index)
        & Save lookup table
        """

        # Read in legacy CAP data (FY19-20)
        cap_static = pd.read_sql('select * from cap_static',con=self.jcc_app.rds_connection)
        # Read in CAP endpoint data (FY24 on)
        cap_endpoint = self.get_endpoint(self.cap_endpoint)

        # Create unique identifier for each proposal (static data already has index)
        cap_endpoint['source'] = self.source
        cap_endpoint = master_index(self.source,cap_endpoint,['unique_id'])

        # Preserve raw API data in lookup
        self.lookup = self._lookup_table(cap_endpoint)
        
        # Standardize column names across endpoint / static data
        cap_endpoint.rename(columns=
            {
                'proposal_title':'title'
                ,'year':'start_year'
            }
        ,inplace=True)

        cap_static.rename(columns=
            {
                'Request Title':'title'
                ,'Fiscal Year':'start_year'
                ,'Award ($K)': 'award'
                ,'Requester First Name': 'principal_investigator.first_name'
                ,'Requester Last Name': 'principal_investigator.last_name'
                ,'Requester Section': 'PIOrg'
                
            }
        ,inplace=True)

        cap_static['principal_investigator.display_name'] = cap_static['principal_investigator.first_name'] + " " + cap_static['principal_investigator.last_name']

        # Combine new & static data
        df = pd.concat([cap_static,cap_endpoint])
       
        # Set update mode
        df = self._update_scan(df)

        self.df = df

    def _master_table(self):

        """
        Standardize & Populate fields in master table 
        """

        master = self.df.copy()

        # Align master and lookup table indices
        self.lookup = self.lookup.loc[self.lookup['master_index'].isin(master['master_index'].unique())]

        # Standardize program
        master['program_office_general'] = self.source
        
        # Standardize sponsors
        master['sponsor_category_general'] = 'INTERNAL'
        master['sponsor_category_specific'] = 'jpl_internal'
        master = master.apply(lambda x: standardize_sponsors(x,program_office='program_office_general',sponsor_type='sponsor_category_specific'),axis=1)

        # Set static values
        master['is_proposal'] = 1
        master['tech_flag'] = 1
        # Last updated start_year
        master['last_updated'] = datetime.now()

        # Initialize missing columns to None
        master = self.jcc_app.RdsOps.check_for_table_cols(master,self.jcc_app.master_cols)
        self.master = master[self.jcc_app.master_cols]

    def _mapping_table(self):

        """
        Map JPL Strategic Technology, NASA Technology, JPL Technology, & JPL Science Taxonomies
        """

        taxonomy = self.df.copy()
        text_cols = ['title']

        taxonomy, self.tech_keywords = taxonomy_mapping_pipeline(self.jcc_app.RdsOps
                                                                    ,taxonomy
                                                                    ,text_cols
                                                                    ,self.jcc_app.mapping_cols
                                                                )
        
        # Store text in separate table
        self.document_text = taxonomy[['master_index','text']]
        self.taxonomy = taxonomy.drop(columns={'text','abstract','objective','relevance','approach','significance'})

    def _author_tables(self):

        authors = self.df.copy()

        Authors = CapAuthors(authors,self.source)
        self.author_table, self.author_org_table, self.master_org_table = Authors._run_()

    def _participating_orgs(self):
    
        self.participating_orgs = self.author_table[['master_index','directorate','division','section','section_group']].drop_duplicates(keep='first')
        
    def _yearly_funding(self):

        funding = self.df.copy()

        # Standardize column names
        funding.rename(columns={
                                'award':'yearly_funding'
                                ,'start_year': 'year'
                            }
        ,inplace=True)

        # Calculate FTE
        funding['yearly_fte'] = funding['yearly_funding'] / 250000

        # Subset relevant columns
        self.funding = funding[['master_index','year','yearly_funding','yearly_fte']]

    def _update(self):

        self.jcc_app.RdsOps.update_tables(
            [self.lookup
            ,self.master
            ,self.taxonomy
            ,self.document_text
            ,self.tech_keywords
            ,self.author_table
            ,self.author_org_table
            ,self.master_org_table
            ,self.participating_orgs
            ,self.funding]
            ,self.source
        )

    def _run_(self):

        logging.info(f'Reading in {self.source} Excel File')

        logging.info(f'Standardize {self.source} data')
        self._standardize()
        self._master_table()
        self._mapping_table()
        self._author_tables()
        self._participating_orgs()
        self._yearly_funding()
        self._update()


