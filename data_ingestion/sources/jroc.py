# imports #
from app import JCC_App
from utils.data_cleaning.general.sponsor_standardization import standardize_sponsors
from utils.data_cleaning.general.create_master_index import *
from utils.data_cleaning.general.update_scan import *
from utils.data_cleaning.taxonomy.rag_mapper import taxonomy_mapping_pipeline
from utils.data_cleaning.author_network.jroc_author_network import JrocAuthors
from datetime import datetime
import pandas as pd
import requests
import logging
import json

class UpdateJroc:

    def __init__(self
        ,jcc_app
        ,source
    ):

        self.jcc_app = jcc_app
        self.source = source
        self.jroc_endpoint = "https://soasw-dev.jpl.nasa.gov/imrportal/jrocawards_v1"

    @staticmethod
    def get_endpoint(endpoint):
        r = requests.get(endpoint,verify=False)
        data = r.json()['data']
        df = pd.json_normalize(data)

        return df

    def _ingest_data(self):

        self.df = self.get_endpoint(self.jroc_endpoint)

    def _lookup_table(self,df):

        '''
        Store raw data in lookup table
        '''

        # Do not include columns that are in master table / doc text table (w/ exception of PK)
        lookup_exclusions = self.jcc_app.master_cols + ['uuid_text']
        lookup_exclusions.remove('master_index')
        lookup_columns = [col for col in df.columns if col not in lookup_exclusions]
        lookup = df[lookup_columns].astype('str')

        # Add dummy jroc boolean to differentiate jroc vs pdrdf lookup
        lookup['is_jroc'] = 1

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

        df = self.df

        # Create unique identifier for each proposal
        df['source'] = self.source
        df = master_index(self.source,df,['unique_id'])

        # Preserve raw API data in lookup
        self.lookup = self._lookup_table(df)

        # Standardize column names
        df.rename(columns=
            {'proposal_title':'title'
            ,'trl_anticipated':'trl_end'
            ,'category': 'program_office_general'
            ,'year': 'start_year'
            }
        ,inplace=True)

        # Standardize focus / sub-focus areas
        df['focus_area'] = df['topic_primary_category'] + " - " + df['topic_primary_subcategory']
        df['sub_focus_area'] = df['topic_secondary_category'] + " - " + df['topic_secondary_subcategory']

        # Set update mode
        df = self._update_scan(df)

        self.df = df

    def _master_table(self):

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
        master['last_updated'] = datetime.now()

        # Initialize missing columns to None
        master = self.jcc_app.RdsOps.check_for_table_cols(master,self.jcc_app.master_cols)
        self.master = master[self.jcc_app.master_cols]

    def _mapping_table(self):

        """
        Maps JPL Strategic Technology, NASA Technology, JPL Technology, & JPL Science Taxonomies
        """

        taxonomy = self.df.copy()

        text_cols = ['title'
            ,'subcategory'
            ,'topic_primary_category'
            ,'topic_primary_subcategory'
            ,'topic_secondary_category'
            ,'topic_secondary_subcategory'
        ]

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

        Authors = JrocAuthors(authors,self.source)
        self.author_table, self.author_org_table, self.master_org_table = Authors._run_()

    def _participating_orgs(self):

        participating_orgs = self.author_table[['master_index','directorate','division','section','section_group']].drop_duplicates(keep='first')
        self.participating_orgs = participating_orgs.dropna(subset=['directorate','division','section','section_group'])

    def _funding_table(self):

        funding = self.df.copy()

        # Standardize column names
        funding.rename(columns={'award':'yearly_funding', 'start_year':'year'},inplace=True)
        # Calc fte estimate
        funding['yearly_fte'] = funding['yearly_funding'].astype('float64') / 250000
        # Subset columns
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

        logging.info(f'Ingesting data from {self.source} API')
        self._ingest_data()
        logging.info(f'Standardizing {self.source} data')
        self._standardize()
        self._master_table()
        self._mapping_table()
        self._author_tables()
        self._participating_orgs()
        self._funding_table()
        self._update()








