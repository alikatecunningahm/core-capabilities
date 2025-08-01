# imports #
from app import JCC_App
from utils.data_cleaning.general.sponsor_standardization import standardize_sponsors
from utils.data_cleaning.general.create_master_index import *
from utils.data_cleaning.general.update_scan import *
from utils.data_cleaning.general.deduplicate_titles import *
from utils.data_cleaning.taxonomy.utils.tech_keywords import *
from utils.data_cleaning.taxonomy.utils.text_column import *
from utils.data_cleaning.author_network.techprojects_author_network import TechprojectsAuthors
from datetime import datetime
from pathlib import Path
import pandas as pd
import logging
import re
import os

class UpdateTechprojects:

    def __init__(self
        ,jcc_app
        ,source
        ,techprojects_path=Path.joinpath(Path(__file__).resolve().parents[2],'documents','technology_projects.xlsx')
    ):

        self.jcc_app = jcc_app
        self.source = source
        self.df = pd.read_excel(techprojects_path, engine='openpyxl')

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

        df = self.df

        # Format column names for database
        df = self.jcc_app.RdsOps.standardize_columns(df)

        # Clean titles for master index calculation
        df = standardize_proposal_title(df,'title','cleaned_title')
        
        # Create unique identifier for each proposal
        df['source'] = self.source
        df = master_index(self.source,df,['cleaned_title','PI_Org'])

        self.lookup = df.copy()

        # Standardize column names
        df.rename(columns={
                            'funding_$': 'yearly_funding'
                            ,'fte':'yearly_fte'
                            ,'Sponsor_Short': 'sponsor_short'
                            ,'Sponsor_Full': 'sponsor_full'
                        }
        ,inplace=True)
        
        # Set update mode
        df = self._update_scan(df)

        self.df = df

    def _master_table(self):

        master = self.df.copy()

        # Align master and lookup table indices
        self.lookup = self.lookup.loc[self.lookup['master_index'].isin(master['master_index'].unique())]

       # Standardize sponsors
        master['sponsor_category_general'] = master.apply(lambda x: 'DIRECT' if 'NASA' in x['sponsor_short'] else 'INTERNAL', axis=1)
        master['sponsor_category_specific'] = master.apply(lambda x: 'nasa' if 'DIRECT' in x['sponsor_category_general'] else 'jpl_internal',axis=1) 
        master = master.apply(lambda x: standardize_sponsors(x,sponsor_name='sponsor_full',sponsor_type='sponsor_category_specific'),axis=1)

        # Extract start year / set last updated
        master['start_year'] = master['date'].str.split(",",expand=True)[0].str.strip()
        master['start_year'] = master['start_year'].fillna(value=master['date'])
        # Explicitly cast as string for consistency 
        master['start_year'] = master['start_year'].astype('str')

        master['last_updated'] = datetime.now()

        # Set static values
        master[['is_financial_record','has_financial_record']] = 1
        master['tech_flag'] = 1

        # Initialize missing columns to None
        master = self.jcc_app.RdsOps.check_for_table_cols(master,self.jcc_app.master_cols)
        # Subset relevant columns
        self.master = master[self.jcc_app.master_cols]

    def _mapping_table(self):

        """
        No meaningful text available for classified tasks, so all taxonomy values are set to null
        """

        taxonomy = self.df.copy()

        # Create text column
        taxonomy = text_column(taxonomy,['title'])
        # This isn't really relevant since we aren't mapping any values
        taxonomy['iteration'] = self.mapping_iteration
        
        # Make sure all necessary taxonomy columns are present in dataframe
        taxonomy = self.jcc_app.RdsOps.check_for_table_cols(taxonomy,self.jcc_app.mapping_cols)
        taxonomy = taxonomy[self.jcc_app.mapping_cols]
        
        # Extract technology keywords
        self.tech_keywords = tech_keywords(taxonomy)

        # Subset / drop relevant columns 
        self.document_text = taxonomy[['master_index','text']]
        self.taxonomy = taxonomy.drop(columns={'text','abstract','objective','relevance','approach','significance'})

    def _author_tables(self):

        authors = self.df.copy()

        Authors = TechprojectsAuthors(authors,self.source)
        self.author_table, self.author_org_table, self.master_org_table = Authors._run_()

    def _participating_orgs(self):
    
        self.participating_orgs = self.author_table[['master_index','directorate','division','section','section_group']].drop_duplicates(keep='first')
        
    def _yearly_funding(self):

        yearly_funding = self.df.copy()

        # Subset columns
        yearly_funding.rename(columns={'date':'year'},inplace=True)
        yearly_funding = yearly_funding[['master_index','year','yearly_funding','yearly_fte']]
        yearly_funding = yearly_funding.astype('str')
        
        # Convert strings to lists
        yearly_funding['year'] =  yearly_funding['year'].str.split(",")
        yearly_funding['yearly_funding'] =  yearly_funding['yearly_funding'].str.split(",")
        yearly_funding['yearly_fte'] = yearly_funding['yearly_fte'].str.split(",")
        
        # New line item for each year/funding/fte value
        yearly_funding = yearly_funding.set_index('master_index')
        yearly_funding = yearly_funding.dropna()
        yearly_funding = yearly_funding.explode(['year','yearly_funding','yearly_fte']).reset_index()
        
        # Sum funding over years to prevent duplicate PK creation
        yearly_funding[['yearly_funding','yearly_fte']] = yearly_funding[['yearly_funding','yearly_fte']].astype('float64')
        self.yearly_funding = yearly_funding.groupby(['master_index','year']).sum().reset_index()

    def _update(self):

        self.jcc_app.RdsOps.update_tables(
            [self.lookup
            ,self.master
            ,self.taxonomy
            ,self.document_text
            ,self.author_table
            ,self.author_org_table
            ,self.master_org_table
            ,self.participating_orgs
            ,self.yearly_funding]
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







