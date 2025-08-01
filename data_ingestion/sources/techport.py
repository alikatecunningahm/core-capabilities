# imports #
from app import JCC_App
from utils.data_cleaning.general.sponsor_standardization import standardize_sponsors
from utils.data_cleaning.general.deduplicate_titles import *
from utils.data_cleaning.general.create_master_index import *
from utils.data_cleaning.general.calc_fiscal_year import calc_fiscal_year
from utils.data_cleaning.general.update_scan import *
from utils.data_cleaning.taxonomy.rag_mapper import taxonomy_mapping_pipeline
from utils.data_cleaning.taxonomy.techport_taxonomy import TechportTaxonomy
from utils.data_cleaning.author_network.techport_author_network import TechportAuthors
from utils.config.open_yaml import open_yaml
from datetime import datetime
from pathlib import Path
from tqdm import tqdm
import pandas as pd
import requests
import logging
import json
import os

class UpdateTechport:

    def __init__(self
        ,jcc_app
        ,source
    ):

        self.jcc_app = jcc_app
        self.source = source
        self.nasa_api_key = os.getenv('NASA_API')
        self.techport_api = 'https://techport.nasa.gov/api/projects?updatedSince=1990-01-01'

    def _get_project_ids(self):

        try:
            r = requests.get(self.techport_api,headers={'Authorization': self.nasa_api_key})
            projects = r.json()['projects']

        except:
            if r.status_code == 419: 
                logging.info(f'{r.status_code}: API token expired. Please generate a new key at https://techport.nasa.gov/help/articles/api.')
                exit()

        p_ids = []
        for p in projects:
            p_ids.append(p['projectId'])

        return p_ids

    ##TODO: Change refresh to True once API issue is resolved
    def _ingest_data(self,refresh=False):

        if refresh:
            p_ids = self._get_project_ids()
            docs = []

            for idx in tqdm(p_ids, mininterval=10):

                try:
                    r = requests.get(f'https://techport.nasa.gov/api/projects/{idx}',headers={'Authorization': self.nasa_api_key})
                    doc = r.json()['project']

                    # Get funding info in better format
                    years = []
                    funding = []
                    
                    for key in doc['funding'].keys():
                        years.append(key)
                        funding.append(doc['funding'][key])
                    doc['year'] = years
                    doc['yearly_funding'] = funding
                    doc['projectDuration'] = doc['endYear'] - doc['startYear']

                    docs.append(doc)

                except:
                    # Sleep for an hour
                    if r.status_code == 419: 
                        logging.info(f'{r.status_code}: API token expired. Please generate a new key at https://techport.nasa.gov/help/articles/api.')
                        exit()

            # Cache file for later use
            with open(Path.joinpath(Path(__file__).resolve().parents[2],'documents','techport_cache.json'), 'w') as f:
                json.dump(docs, f)

        # If we don't want to load fresh data           
        else:
            with open(Path.joinpath(Path(__file__).resolve().parents[2],'documents','techport_cache.json')) as f:
                docs = json.load(f) 

        self.df = pd.json_normalize(docs)

    def _lookup_table(self,df):

        '''
        Store raw data in lookup table
        '''

        lookup = df[['master_index','title','projectId']]

        return lookup

    def _handle_duplicates(self,df):

        """
        Drop overlapping RTD, GetFunded, and CIF proposals
        """

        # Drop RTD proposals
        df = df.loc[~df['program_office_specific'].str.contains('JPL IRAD')]
        # Drop GetFunded proposals
        getfunded_techport_dupes = pd.read_sql('getfunded_techport_duplicates',con=self.jcc_app.rds_connection)
        df = df.loc[~df['projectId'].isin(getfunded_techport_dupes['techport_projectId'].unique())]

        # Drop CIF duplicates
        cif_techport_dupes = pd.read_sql('cif_techport_duplicates',con=self.jcc_app.rds_connection)
        df = df.loc[~df['projectId'].isin(cif_techport_dupes['techport_projectId'].unique())]

        return df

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
        Create master indicies, standardize column names 
        """

        df = self.df

        # Create unique identifier for each proposal
        df['source'] = self.source
        df = master_index(self.source,df,['projectId'])

        # Preserve raw API data in lookup
        self.lookup = self._lookup_table(df)

        # Calulcate Fiscal Year to align with other data sources
        df = df.apply(lambda x: calc_fiscal_year(x,'startMonth','startYear'),axis=1)

        # Standardize column names
        df.rename(columns={
                            'program.title': 'program_office_specific'
                            ,'program.responsibleMd.organizationName': 'sponsor_full'
                            ,'program.responsibleMd.acronym': 'sponsor_short'
                            ,'startTrl': 'trl_start'
                            ,'currentTrl': 'trl_current'
                            ,'endTrl':'trl_end'
            }
        ,inplace=True)

        # We are treating each leg of the project as a separate proposal, rendering the trl_current field useless
        df['trl_start'] = df.apply(lambda x: x['trl_current'] if pd.notnull(x['trl_current']) else x['trl_start'],axis=1)

        # Standardize title names for de-duplicate title logic
        df = standardize_proposal_title(df,'title','cleaned_title')

        # Store data for de-duplication method BEFORE update scan - otherwise we will drop CIF records
        self.deduplicate_parent = df.copy()

        # Drop duplicate proposals
        df = self._handle_duplicates(df)

        # Set update mode
        df = self._update_scan(df)

        self.df = df

    @staticmethod
    def _clean_program_office_general(x):

        if 'CIF' in x:
            return 'CIF'
        elif 'IRAD' in x:
            return 'RTD'
        else:
            return x

    @staticmethod
    def _clean_sponsor_category_specific(x):

        ''' Distinguish between RTD and Direct '''

        if (x['sponsor_category_general'] == 'INTERNAL') and ("JPL" not in x['program_office_specific']):
            return "other_nasa_center_internal"
        else:
            return "nasa"

    def _master_table(self):

        """
        Map master table values & subset
        """
    
        master = self.df.copy()

        # Align master and lookup table indices
        self.lookup = self.lookup.loc[self.lookup['master_index'].isin(master['master_index'].unique())]

        # To avoid lambda TypeError
        master.fillna(value='',inplace=True)
                
        # Standardize program
        master['program_office_general'] = master['program_office_specific'].apply(lambda x: self._clean_program_office_general(x))
        
        # Standardize sponsor
        master['sponsor_category_general'] = master['program_office_general'].apply(lambda x: 'INTERNAL' if 'RTD' in x else 'DIRECT')
        master['sponsor_category_specific'] = master.apply(lambda x: self._clean_sponsor_category_specific(x),axis=1)
        master = master.apply(lambda x: standardize_sponsors(x,sponsor_name='sponsor_full',sponsor_type='sponsor_category_specific',program_office='program_office_general'),axis=1)

        # Set static values
        master['is_proposal'] = 1
        master['tech_flag'] = 1
        master['last_updated'] = datetime.now()
         
        # Initialize missing columns to None
        master = self.jcc_app.RdsOps.check_for_table_cols(master,self.jcc_app.master_cols)
        self.master = master[self.jcc_app.master_cols]

    def _mapping_table(self):

        """
        Extracts exisiting NASA Taxonomy Codes + Labels 
        & maps null JPL Strategic Technology, NASA Technology, JPL Technology, & JPL Science Taxonomies
        """

        taxonomy = self.df.copy()

        # Make sure all necessary taxonomy columns are present in dataframe
        taxonomy = self.jcc_app.RdsOps.check_for_table_cols(taxonomy,self.jcc_app.mapping_cols)
        # Process raw NASA Taxonomy data
        TaxonomyMapper = TechportTaxonomy(db_connection=self.jcc_app.rds_connection,df=taxonomy)
        self.taxonomy = TaxonomyMapper._taxonomy_mapper()

        text_cols = ["title",
                    "benefits",
                    "description",
                    "primary_NASA_TX_L1_Code",
                    "primary_NASA_TX_L2_Code",
                    "primary_NASA_TX_L3_Code",
                    "primary_NASA_TX_L1_Label",
                    "primary_NASA_TX_L2_Label",
                    "primary_NASA_TX_L3_Label",
                    "secondary_NASA_TX_L1_Code",
                    "secondary_NASA_TX_L2_Code",
                    "secondary_NASA_TX_L3_Code",
                    "secondary_NASA_TX_L1_Label",
                    "secondary_NASA_TX_L2_Label",
                    "secondary_NASA_TX_L3_Label",
                    "tertiary_NASA_TX_L1_Code",
                    "tertiary_NASA_TX_L2_Code",
                    "tertiary_NASA_TX_L3_Code",
                    "tertiary_NASA_TX_L1_Label",
                    "tertiary_NASA_TX_L2_Label",
                    "tertiary_NASA_TX_L3_Label",
                    "quaternary_NASA_TX_L1_Code",
                    "quaternary_NASA_TX_L2_Code",
                    "quaternary_NASA_TX_L3_Code",
                    "quaternary_NASA_TX_L1_Label",
                    "quaternary_NASA_TX_L2_Label",
                    "quaternary_NASA_TX_L3_Label"]

        # Maps null values using RAG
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

        Authors = TechportAuthors(authors,self.source)
        self.author_table, self.author_org_table, self.master_org_table = Authors._run_()

    @staticmethod    
    def calc_years_covered(x):

        # Generate list of years covered by project if list is currently empty
        if not x['year']:
            i=0
            yearsCovered=[]
            if x['projectDuration'] > 0:
                while i <= x['projectDuration']:
                    yearsCovered.append(x['start_year']+i)
                    i+=1
            else:
                yearsCovered.append(x['start_year'])
                
        else:
            yearsCovered = x['year']

        return yearsCovered

    @staticmethod
    def fill_null_funding(x):

        if not x['yearly_funding']:
            yearlyFunding = [None]*len(x['year'])
        else:
            yearlyFunding = x['yearly_funding']

        return yearlyFunding

    def yearly_funding(self):

        # Subset relevant columns
        funding = self.df[['master_index','year','yearly_funding','projectDuration','start_year']]
        # Fill null years
        funding['year'] = funding.apply(lambda x: self.calc_years_covered(x),axis=1)
        # Fill null funding
        funding['yearly_funding'] = funding.apply(lambda x: self.fill_null_funding(x),axis=1)
        # Explode year / funding values
        funding = funding.set_index('master_index').explode(['year','yearly_funding']).reset_index()
        # Remove non-numeric values
        funding['yearly_funding'] = funding['yearly_funding'].str.replace(r'[^0-9]','',regex=True)
        # Cast as float
        funding['yearly_funding'] = funding['yearly_funding'].astype('float64')
        # Estimate FTE
        funding['yearly_fte'] = funding['yearly_funding'].astype('float64')/250000
        
        self.funding = funding.drop(columns={'projectDuration','start_year'})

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
            ,self.funding]
            ,self.source
        )

    def _run_(self):

        logging.info(f'Ingesting data via {self.source} API')
        self._ingest_data(refresh=False)
        self._standardize()
        self._master_table()
        self._mapping_table()
        self._author_tables()
        self.yearly_funding()
        self._update()


