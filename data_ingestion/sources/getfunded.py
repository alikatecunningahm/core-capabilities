# imports #
from app import JCC_App
from utils.data_cleaning.general.sponsor_standardization import standardize_sponsors
from utils.data_cleaning.general.create_master_index import *
from utils.data_cleaning.general.calc_fiscal_year import calc_fiscal_year
from utils.data_cleaning.general.update_scan import *
from utils.data_cleaning.general.deduplicate_titles import *
from utils.data_cleaning.taxonomy.getfunded_taxonomy import GetfundedTaxonomy
from utils.data_cleaning.taxonomy.rag_mapper import taxonomy_mapping_pipeline
from utils.data_cleaning.taxonomy.utils.text_column import *
from utils.data_cleaning.author_network.getfunded_author_network import GetfundedAuthors
from requests.auth import HTTPBasicAuth
from datetime import datetime
import pandas as pd
import numpy as np
import requests
import logging
import uuid
import sys
import re
import os

class UpdateGetfunded:

    def __init__(self
        ,jcc_app
        ,source
    ):

        self.jcc_app = jcc_app
        self.source = source
        self.getfunded_endpoint = "https://foundry-ap.jpl.nasa.gov:8443/api/proposal/corecomp_list"

    def _ingest_data(self):

        r = requests.get(self.getfunded_endpoint
                         ,auth=HTTPBasicAuth(os.getenv('GET_FUNDED_USERNAME'), os.getenv('GET_FUNDED_PASSWORD'))
                         ,headers={"accept":"application/json"}
                         ,verify=False
        )

        data = r.json()
        self.df = pd.DataFrame(data)

    def _master_index(self,df):

        '''
        Create unique identifier for each proposal
        '''

        df['source'] = self.source
        df = master_index(self.source,df,['proposal_number','id'])

        return df   

    @staticmethod
    def extract_month_year(x,date_column,month_column,year_column):
        """
        :param: x - dataframe
        :param: date_column - column to extract month & year from
        :param: month_column - name of extracted month column
        :param: year_column - name of extracted year column
        """
    
        if pd.notnull(date_column):
            x[year_column], x[month_column] = pd.to_datetime(date_column).year, pd.to_datetime(date_column).month
        return x

    def _lookup_table(self,df):

        '''
        Store raw data in lookup table
        '''

        # Do not include columns that are in master table / doc text table (w/ exception of PK)
        lookup_exclusions = self.jcc_app.master_cols + ["uuid_text", "abstract"]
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

    def _clean_program_office_general(self,x):

        '''
        # Extract general funding office (RTD, PDRDF, SURP)
        '''

        if 'SURP' in x:
            return 'SURP'
        elif 'PDRDF' in x:
            return 'PDRDF'
        elif 'RTD' in x or 'R&TD' in x:
            return 'RTD'
        else:
            return x

    def _clean_program_office_specific(self,x):

        '''
        Extract specific funding office (TRTD, SRTD, PDRDF, SURP)
        '''

        if 'R&TD Topic Areas' in x['program_ofc']:
            return 'Topic RTD'
        elif 'R&TD Strategic' in x['program_ofc']:
            return 'Strategic Initiative RTD'
        elif 'Spontaneous' in x['program_ofc']:
            return 'Innovative Spontaneous Concepts RTD'
        else:
            return ""

    @staticmethod
    def filters(df):

        '''
        Apply necessary filters
        '''

        df = df.loc[~df['program_ofc'].fillna(value='').str.contains('R&TD')]
        df = df.loc[~df['program_ofc'].fillna(value='').str.contains('SURP')]

        return df


    def _standardize(self):

        df = self.df

        # Create unique identifier for each proposal
        df = self._master_index(df)

        # Preserve raw API data in lookup
        self.lookup = self._lookup_table(df)

        # Technology proposal boolean
        df['tech_flag'] = df['is_technology_proposal'].apply(lambda x: 1 if x==True else 0)
        
        # Standardize column names
        df.rename(columns={
                            'proposal_title': 'title'
                            ,'sponsor_category': 'sponsor_category_specific'
                            ,'proposal_number': 'project_number'
                }
        ,inplace=True)

        # Extract sponsor directorate (here instead of in master function due to de-duplicate title logic)
        df['sponsor_directorate'] = df['program_ofc'].str.extract('(\d{1,2}x|\d{4})')

        # Extract month, year from Est. Start Date & Proposal Due Date
        df=df.apply(lambda x: self.extract_month_year(x,x['est_start_date'],'est_start_month','est_start_year'),axis=1)
        df=df.apply(lambda x: self.extract_month_year(x,x['proposal_due_date'],'proposal_due_month','proposal_due_year'),axis=1)
        
        # If Est. Start Date is null, fill with proposal due month & proposal due year + 1
        df['est_start_year'].fillna(value=df['proposal_due_year']+1,inplace=True)
        df['est_start_month'].fillna(value=df['proposal_due_month'],inplace=True)

        # Convert Calendar Year to Fiscal Year (to align with other sources)
        df = df.apply(lambda x: calc_fiscal_year(x,'est_start_month','est_start_year'),axis=1)

        # Extract general & specific program offices (here instead of master due to de-duplicate title logic)
        df['program_ofc'] = df['program_ofc'].fillna(value='')
        df['program_office_general'] = df.apply(lambda x: self._clean_program_office_general(x['program_ofc']),axis=1)
        df['program_office_specific'] = df.apply(lambda x: self._clean_program_office_specific(x),axis=1)

        # Standardize title names for de-duplicate title logic
        df = standardize_proposal_title(df,'title','cleaned_title')

        # If we are augmenting RTD&SURP child records with GetFunded parent data, we need to store the dataframe before dropping R&TD/SURP records & scanning for updates
        self.deduplicate_parent = df.copy()

        # Drop all RTD & SURP records (we will get these from the dedicated getfunded/surp endpoints)
        df = self.filters(df)

        # Set update mode
        df = self._update_scan(df)

        # If we are augmenting Getfunded child records with Techport parent data, save the dataframe after dropping R&TD/SURP records & scanning for updates
        self.deduplicate_child = df.copy()

        self.df = df

    def _handle_duplicates(self):

        """
        GetFunded contains records that may also be present in RTD/SURP/TECHPORT
        This method handles the duplicates by removing them from GF data (RTD/SURP) / augmenting GF records with TP data
        """ 
        getfunded = self.df
        original_gf_columns = getfunded.columns.tolist()

        # Read in Getfunded/Techport duplicate table
        getfunded_techport_dupes = pd.read_sql('select * from getfunded_techport_duplicates',con=self.jcc_app.rds_connection)
        # Filter down to exact title / year matches
        getfunded_techport_dupes = getfunded_techport_dupes.loc[getfunded_techport_dupes['getfunded_start_year']==getfunded_techport_dupes['techport_start_year']]

        # Merge back with original Getfunded data
        getfunded = getfunded.merge(getfunded_techport_dupes[['getfunded_master_index','techport_projectId','techport_trl_start','techport_trl_end','techport_description','techport_benefits']],left_on='master_index',right_on='getfunded_master_index',how='left')

        # Extract additional information from Getfunded records
        getfunded = getfunded.apply(lambda x: blend_data(x
                                                ,blend_columns=['trl_start','trl_end']
                                                ,blend_source="techport"
                                                ,blend_id_column="techport_projectId")
                                        ,axis=1)

        self.df = getfunded

    def _master_table(self):

        """
        Map master table values & subset
        """

        master = self.df.copy()

        # Align master and lookup table indices
        self.lookup = self.lookup.loc[self.lookup['master_index'].isin(master['master_index'].unique())]

        # Define type of document 
        master['is_proposal'] = 1
        master['has_task_plan'] = master.apply(lambda x: 1 if x['master_index'] in self.jcc_app.tasks_with_linked_proposals['master_index'].unique() else None, axis=1)

        # Standardize sponsor category
        master['sponsor_category_general'] = master['sponsor_category_specific'].apply(lambda x: 'INTERNAL' if x in ['jpl_internal'] else 'DIRECT')
        master = master.apply(lambda x: standardize_sponsors(x,sponsor_name='sponsor_name',sponsor_type='sponsor_category_specific',program_office='program_office_general'),axis=1)
        
        # Set static values
        master['last_updated'] = datetime.now()
        
        # Initialize missing columns to None
        master = self.jcc_app.RdsOps.check_for_table_cols(master,self.jcc_app.master_cols)
        # Subset to master columns
        master = master[self.jcc_app.master_cols]

        self.master=master

    def _mapping_table(self):

        """
        Extracts exisiting NASA Technology Codes + Labels 
        & maps JPL Strategic Technology, NASA Technology, JPL Technology, & JPL Science Taxonomies
        """

        taxonomy = self.df.copy()

        # Make sure all necessary taxonomy columns are present in dataframe
        TaxonomyMapper = GetfundedTaxonomy(db_connection=self.jcc_app.rds_connection,df=taxonomy)
        taxonomy = TaxonomyMapper._run()

        # Add wrap around abstract so we can easily extract it later
        taxonomy['abstract'] = "ABSTRACT: " + taxonomy['abstract'] + "END ABSTRACT"

        text_cols = ['primary_NASA_TA_L1_Label',
                'primary_NASA_TA_L2_Label',
                'primary_NASA_TA_L3_Label',
                'primary_NASA_TA_L4_Label',
                'secondary_NASA_TA_L1_Label',
                'secondary_NASA_TA_L2_Label',
                'secondary_NASA_TA_L3_Label',
                'secondary_NASA_TA_L4_Label',
                'primary_JPL_JX_L1_Label',
                'primary_JPL_JX_L2_Label',
                'primary_JPL_JX_L3_Label',
                'primary_JPL_JX_L4_Label',
                'secondary_JPL_JX_L1_Label',
                'secondary_JPL_JX_L2_Label',
                'secondary_JPL_JX_L3_Label',
                'secondary_JPL_JX_L4_Label',
                'abstract',
                'title',
                'focus_area',
                'sub_focus_area',
                'techport_description',
                'techport_benefits']

        # If running on a subset of data, it is possible that not all of these columns are in the dataframe
        text_cols = [col for col in text_cols if col in self.df.columns]

        taxonomy, self.tech_keywords = taxonomy_mapping_pipeline(self.jcc_app.RdsOps
                                                                    ,taxonomy
                                                                    ,text_cols
                                                                    ,self.jcc_app.mapping_cols
                                                                )
        
        # Per agreement with GetFunded team, we must remove abstract from text before storing in database
        taxonomy['text'] = taxonomy['text'].astype(str)
        taxonomy['text'] = taxonomy['text'].str.replace(r'ABSTRACT:.+END ABSTRACT','',regex=True)

        # Store text in separate table
        self.document_text = taxonomy[['master_index','text']]        
        self.taxonomy = taxonomy.drop(columns={'text','abstract','objective','relevance','approach','significance'})

    def _author_tables(self):

        authors = self.df.copy()
        Authors = GetfundedAuthors(authors,self.source)

        self.author_table, self.author_org_table, self.master_org_table = Authors._run_()

    def _participating_orgs(self):
    
        participating_orgs = self.author_table[['master_index','directorate','division','section','section_group']].drop_duplicates(keep='first')
        participating_orgs.dropna(subset=['directorate','division','section','section_group'],inplace=True)

        self.participating_orgs = participating_orgs

    def _yearly_funding(self):

        funding = self.df.copy()

        # Fill null funding values so they don't drop out of funding table
        funding['funding']=funding['funding'].apply(lambda x: dict({1:0}) if x=={} else x)

        # Expand funding / wf info
        funding = funding.set_index('master_index')['funding'].apply(pd.Series).stack().reset_index()
        wf = self.df.set_index('master_index')['workforce'].apply(pd.Series).stack().reset_index()

        #  Standardize column names / values
        funding.rename(columns={0:'yearly_funding'},inplace=True)
        wf.rename(columns={0:'yearly_fte'},inplace=True)
        # Only multiply funding amount by 1K if result is less than 10M per meeting on 8/17/21
        funding['yearly_funding'] = funding['yearly_funding'].apply(lambda x: x*1000 if x*1000 <= 10E6 else x)

        # Merge explanded funding / wf info with start year
        funding_years = self.df[['master_index','start_year']]
        funding_wf = funding.merge(wf,how='left',on=['master_index','level_1'])
        funding_wf = funding_wf.merge(funding_years,how='left',on='master_index')

        # Remove totals to prevent data duplication
        funding_wf = funding_wf.loc[funding_wf['level_1']!='total']

        # Calculate funding year by adding start year to expanded index
        # First fill null start years to avoid PK duplicates
        funding_wf['start_year'].fillna(value=0,inplace=True)
        funding_wf['level_1'] = funding_wf['level_1'].astype('int64')
        funding_wf['year'] = funding_wf.apply(lambda x: x['start_year'] + (x['level_1'] - 1) if x['level_1'] > 1 else x['start_year'],axis=1)
        
        # Attempt to correct WF values ~ if WF > 1.5*yearly_funding/250K use calculated WF instead
        funding_wf['calc_wf'] = funding_wf['yearly_funding'] / 250000
        funding_wf['yearly_fte'] = funding_wf.apply(lambda x: x['calc_wf'] if (x['yearly_fte'] > (1.5*x['calc_wf']) or (x['yearly_fte'] == 0.0)) else x['yearly_fte'],axis=1) 

        # Drop unnecessary columns
        funding_wf.drop(columns={'start_year','calc_wf','level_1'},inplace=True)
        
        self.funding_wf = funding_wf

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
            ,self.funding_wf]
            ,self.source
        )
        
    def _run_(self):

        logging.info(f'Ingesting {self.source} data from GetFunded API')
        self._ingest_data()
        logging.info(f'Standardize {self.source} data')
        self._standardize()
        self._handle_duplicates()
        self._master_table()
        self._mapping_table()
        self._author_tables()
        self._participating_orgs()
        self._yearly_funding()
        logging.info(f'Updating all {self.source} tables')
        self._update()

















