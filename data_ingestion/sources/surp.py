# imports #
from app import JCC_App
from utils.data_cleaning.general.sponsor_standardization import standardize_sponsors
from utils.data_cleaning.general.create_master_index import *
from utils.data_cleaning.general.update_scan import *
from utils.data_cleaning.general.deduplicate_titles import *
from utils.data_cleaning.taxonomy.rag_mapper import taxonomy_mapping_pipeline
from utils.data_cleaning.author_network.surp_author_network import SurpAuthors
from bs4 import BeautifulSoup
from datetime import datetime
import pandas as pd
import requests
import logging
import json

class UpdateSurp:

    def __init__(self
        ,jcc_app
        ,source
    ):

        self.jcc_app = jcc_app
        self.source = source
        self.surp_endpoint = "https://soasw.jpl.nasa.gov:443/imrportal/surpawards_v1"
        self.reports_endpoint = "https://soasw.jpl.nasa.gov/imrportal/reports_v1"

    @staticmethod
    def get_endpoint(endpoint):
        r = requests.get(endpoint,verify=False)
        data = r.json()['data']
        df = pd.json_normalize(data)

        return df

    @staticmethod
    def clean_html(text):
        # Function to clean HTML from a string
        soup = BeautifulSoup(text, 'lxml')

        return soup.get_text()

    def _ingest_data(self):

        # Ingest SURP endpoint
        df = self.get_endpoint(self.surp_endpoint)

        # Normalize dictionary
        df = df.set_index('primary_affiliation')['proposals'].explode().reset_index()
        df = df.set_index('primary_affiliation')['proposals'].apply(pd.Series).reset_index()

        # Ingest Reports endpoint
        self.reports = self.get_endpoint(self.reports_endpoint)
        self.df = df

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
        lookup['is_surp'] = 1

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

    def _get_reports(self):

        '''
        Get report text for RTD proposals when available
        '''

        reports = self.reports
        df = self.df

        # Standardize program names across rtd/reports endpoints
        reports['program'] = reports['program'].replace({'Innovative Spontaneous Concept':'Innovative Spontaneous Concepts'
                                                        ,'Topic Areas':'Topic'
                                                        ,'Strategic Initiatives': 'Strategic Initiative'})     
        
        # Create reports merge key
        reports['task_year'] = reports['year'].astype('str') + '.' + reports['task_number']

        # Strip HTML attributes from text
        reports = reports.fillna(value='')
        reports[['objective','relevance','approach','significance']] = reports[['objective','relevance','approach','significance']].applymap(self.clean_html)

        # Subset relevant columns
        reports = reports[['program','task_year','report_link','objective','relevance','approach','significance']]

        # Create rtd merge key
        df['task_year'] = df['year'].astype('str') + "." + df['task_number'].astype('str')
        df['category'] = "Strategic University Research Partnerships"

        # Merge RTD endpoint with Report Endpoint on program & unique task id
        df = df.merge(reports,left_on=['category','task_year'], right_on=['program','task_year'], how='left')

        self.df = df

    def _standardize(self):

        df = self.df

        # Clean titles for master index calculation
        df = standardize_proposal_title(df,'proposal_title','cleaned_title')

        # Create unique identifier for each proposal
        df['source'] = self.source
        # If first year is null, the proposal only spans one year
        df['first_year'] = df['first_year'].fillna(value=df['year'])
        df = master_index(self.source,df,['cleaned_title','first_year'])

        # Set update mode (need to do this BEFORE creating unique_df)
        df = self._update_scan(df)

        # Preserve raw API data in lookup
        self.lookup = self._lookup_table(df)

        # Standardize column names
        df.rename(columns=
            {
                'proposal_title':'title'
                ,'trl_anticipated':'trl_end'
            }
        ,inplace=True)

        # Standardize focus / sub-focus areas
        df['focus_area'] = df['topic_primary_category'] + " - " + df['topic_category']
        df['sub_focus_area'] = df['topic_subcategory_category'] + " - " + df['topic_subcategory']

        # In the master table, lookup table, & taxonomy / document text tables we only want one line item per unique proposal
        # As it is, there are multiple lines pre proposal - one per each year of funding
        unique_df = df.sort_values(by=['master_index','year']).drop_duplicates(subset=['master_index','first_year'],keep='first')
        unique_df.rename(columns={'year':'start_year'},inplace=True)
        start_years = unique_df[['master_index','start_year']]

        # Merge complete table with unique_df to drop duplicate titles & get correct start_year (first_year has issues) 
        df = df.merge(start_years,how='inner',on='master_index')

        self.df = df
        self.unique_df = unique_df

        # Standardized df name for de-duplicate function
        self.deduplicate_child = unique_df.copy() 

    def _handle_duplicates(self):

        """
        Augment SURP records that also exist in Getfunded with additional information if possible
        """

        surp = self.unique_df.copy()

        # Read in SURP/Getfunded duplicate table
        surp_techport_dupes = pd.read_sql('select * from surp_getfunded_duplicates',con=self.jcc_app.rds_connection)
        # Filter down to exact title / year matches
        surp_techport_dupes = surp_techport_dupes.loc[surp_techport_dupes['surp_start_year']==surp_techport_dupes['getfunded_start_year']]

        # Merge back with original SURP data
        surp = surp.merge(surp_techport_dupes[['surp_master_index','getfunded_project_number','getfunded_trl_start','getfunded_trl_end','getfunded_focus_area','getfunded_sub_focus_area','getfunded_sponsor_directorate']]
                            ,left_on='master_index'
                            ,right_on='surp_master_index'
                            ,how='left'
                )

        # Extract additional information from Getfunded records
        self.unique_df = surp.apply(lambda x: blend_data(x
                                                ,blend_columns=['trl_start','trl_end','focus_area','sub_focus_area']
                                                ,blend_source="getfunded"
                                                ,blend_id_column="getfunded_project_number")
                                        ,axis=1)

    def _master_table(self):

        master = self.unique_df.copy()

        # Align master and lookup table indices
        self.lookup = self.lookup.loc[self.lookup['master_index'].isin(master['master_index'].unique())]

        # Standardize program
        master['program_office_general'] = self.source

        # Standardize sponsor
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
        Maps null JPL Strategic Technology, NASA Technology, JPL Technology, & JPL Science Taxonomies
        """

        taxonomy = self.unique_df.copy()

        text_cols = ['title'
            ,'focus_area'
            ,'sub_focus_area'
            ,'objective'
            ,'relevance'
            ,'approach'
            ,'significance'
            ,'jpl_secondary_technology'
            ,'jpl_technology'
            ,'nasa_secondary_technology'
            ,'nasa_technology']
            
        # If running on a subset of data, it is possible that not all of these columns are in the dataframe
        text_cols = [col for col in text_cols if col in self.df.columns]

        # Maps null values using RAG
        taxonomy, self.tech_keywords = taxonomy_mapping_pipeline(self.jcc_app.RdsOps
                                                                    ,taxonomy
                                                                    ,text_cols
                                                                    ,self.jcc_app.mapping_cols
                                                                )
        # Store text in separate table
        self.document_text = taxonomy[['master_index','text','objective','relevance','approach','significance']]
        self.taxonomy = taxonomy.drop(columns={'text','abstract','objective','relevance','approach','significance'})

    def _author_tables(self):

        authors = self.df.copy()

        Authors = SurpAuthors(authors,self.source)
        self.author_table, self.author_org_table, self.master_org_table = Authors._run_()

    def _participating_orgs(self):

        participating_orgs = self.author_table[['master_index','directorate','division','section','section_group']].drop_duplicates(keep='first')
        self.participating_orgs = participating_orgs.dropna(subset=['directorate','division','section','section_group'])

    def _funding_table(self):

        funding = self.df.copy()

        # Standardize column names
        funding.rename(columns={'award':'yearly_funding'},inplace=True)
        
        # Replace string characters to cast as float & calc fte
        funding['yearly_funding']=funding['yearly_funding'].replace(',','\.',regex=True)        
        funding['yearly_funding']=funding['yearly_funding'].replace('[^\d.]','',regex=True)
        funding['yearly_fte'] = funding['yearly_funding'].astype('float64') / 250000
        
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

        logging.info(f'Ingesting data from {self.source} endpoint')
        self._ingest_data()
        self._get_reports()
        logging.info(f'Standardizing {self.source} data')
        self._standardize()
        self._handle_duplicates()
        self._master_table()
        self._mapping_table()
        self._author_tables()
        self._participating_orgs()
        self._funding_table()
        self._update()








