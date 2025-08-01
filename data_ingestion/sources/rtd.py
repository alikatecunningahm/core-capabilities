# imports #
from app import JCC_App
from utils.data_cleaning.general.sponsor_standardization import standardize_sponsors
from utils.data_cleaning.general.create_master_index import *
from utils.data_cleaning.general.update_scan import *
from utils.data_cleaning.general.deduplicate_titles import *
from utils.data_cleaning.taxonomy.rag_mapper import taxonomy_mapping_pipeline
from utils.data_cleaning.author_network.rtd_author_network import RtdAuthors
from bs4 import BeautifulSoup
from datetime import datetime
import pandas as pd
import requests
import logging
import json

class UpdateRtd:

    def __init__(self
        ,jcc_app
        ,source
    ):

        self.jcc_app = jcc_app
        self.source = source
        self.isc_endpoint = "https://soasw-dev.jpl.nasa.gov/imrportal/iscawards_v1"
        self.ta_endpoint = "https://soasw-dev.jpl.nasa.gov/imrportal/topicsawards_v1"
        self.si_endpoint = "https://soasw-dev.jpl.nasa.gov/imrportal/siawards_v1"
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

        # Ingest RTD endpoints
        rtd_isc = self.get_endpoint(self.isc_endpoint)
        rtd_ta = self.get_endpoint(self.ta_endpoint)
        rtd_si = self.get_endpoint(self.si_endpoint)

        # Concat all RTD data
        self.df = pd.concat([rtd_isc,rtd_ta,rtd_si]).reset_index(drop=True)

        # Ingest Reports endpoint
        self.reports = self.get_endpoint(self.reports_endpoint)

    def _lookup_table(self,df):

        '''
        Store raw data in lookup table
        '''

        # Do not include columns that are in master table / doc text table (w/ exception of PK)
        lookup_exclusions = self.jcc_app.master_cols + ['uuid_text']
        lookup_exclusions.remove('master_index')
        
        lookup_columns = [col for col in df.columns if col not in lookup_exclusions]
        lookup = df[lookup_columns].astype('str')

        # Add dummy rtd boolean to differentiate rtd vs jroc/pdrdf lookups 
        lookup['is_rtd'] = 1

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

        reports = self.reports.copy()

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
        self.df['task_year'] = self.df['year'].astype('str') + "." + self.df['task_number'].astype('str')
        # Merge RTD endpoint with Report Endpoint on program & unique task id
        self.df = self.df.merge(reports,left_on=['category','task_year'], right_on=['program','task_year'], how='left')

    def _standardize(self):

        df = self.df

        # Create unique identifier for each proposal
        df['source'] = self.source
        # If first year is null, the proposal only spans one year
        df['first_year'] = df['first_year'].fillna(value=df['year'])
        df = master_index(self.source,df,['category','first_year','proposal_number','task_number'])

        # Set update mode (need to do this BEFORE creating unique_df)
        df = self._update_scan(df)

        # Preserve raw API data in lookup
        self.lookup = self._lookup_table(df)

        # Standardize column names
        df.rename(columns={'proposal_title':'title'
            ,'trl_anticipated':'trl_end'
            ,'strategic_initiative.title': 'focus_area'
            ,'subcategory':'sub_focus_area'
            ,'strategic_initiative.orgs': 'sponsor_directorate'
            ,'category':'funding_office_specific'
            }
        ,inplace=True)

        # Standardize title names for de-duplicate title logic
        df = standardize_proposal_title(df,'title','cleaned_title')
        
        # In the master table, lookup table, & taxonomy / document text tables we only want one line item per unique proposal
        # As it is, there are multiple lines pre proposal - one per each year of funding
        unique_df = df.sort_values(by=['master_index','year']).drop_duplicates(subset=['master_index','first_year'],keep='first')
        unique_df.rename(columns={'year':'start_year'},inplace=True) 
        start_years = unique_df[['master_index','start_year']]

        # Merge complete table with unique_df to get correct start_year (first_year has issues) 
        df = df.merge(start_years,how='inner',on='master_index')

        self.df = df
        self.unique_df = unique_df

        # Standardized df name for de-duplicate function
        self.deduplicate_child = unique_df.copy()

    def _handle_duplicates(self):

        """
        Augment RTD records that also exist in Getfunded with additional information if possible
        """

        rtd = self.unique_df.copy()

        # Read in RTD/Getfunded duplicate table
        rtd_techport_dupes = pd.read_sql('select * from rtd_getfunded_duplicates',con=self.jcc_app.rds_connection)
        # Filter down to exact title / year matches
        rtd_techport_dupes = rtd_techport_dupes.loc[rtd_techport_dupes['rtd_start_year']==rtd_techport_dupes['getfunded_start_year']]

        # Merge back with original RTD data
        rtd = rtd.merge(rtd_techport_dupes[['rtd_master_index','getfunded_project_number','getfunded_trl_start','getfunded_trl_end','getfunded_focus_area','getfunded_sub_focus_area','getfunded_sponsor_directorate']],left_on='master_index',right_on='rtd_master_index',how='left')

        # Extract additional information from Getfunded records
        self.unique_df = rtd.apply(lambda x: blend_data(x
                                                ,blend_columns=['trl_start','trl_end','focus_area','sub_focus_area','sponsor_directorate']
                                                ,blend_source="getfunded"
                                                ,blend_id_column="getfunded_project_number")
                                        ,axis=1)


    def _master_table(self):

        master = self.unique_df.copy()

        # Align master and lookup table indices
        self.lookup = self.lookup.loc[self.lookup['master_index'].isin(master['master_index'].unique())]

        # Program values
        master[['program_office_general','source']] = self.source
        master['program_office_specific'] = master['funding_office_specific'].apply(lambda x: x + f" {self.source}")
        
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

        Authors = RtdAuthors(authors,self.source)
        self.author_table, self.author_org_table, self.master_org_table = Authors._run_()

    def _participating_orgs(self):

        participating_orgs = self.author_table[['master_index','directorate','division','section','section_group']].drop_duplicates(keep='first')
        self.participating_orgs=participating_orgs.dropna(subset=['directorate','division','section','section_group'])

    def _funding_table(self):

        funding = self.df.copy()

        # Standardize column names
        funding.rename(columns={'award':'yearly_funding'},inplace=True)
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

        logging.info(f'Ingesting data from {self.source} Endpoints')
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



