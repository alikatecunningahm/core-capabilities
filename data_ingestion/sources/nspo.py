# imports #
from app import JCC_App
from utils.data_cleaning.general.create_master_index import *
from utils.data_cleaning.general.update_scan import *
from utils.data_cleaning.general.deduplicate_titles import *
from utils.data_cleaning.taxonomy.utils.tech_keywords import *
from utils.data_cleaning.taxonomy.utils.text_column import *
from utils.data_cleaning.author_network.nspo_author_network import NspoAuthors
from datetime import datetime
from pathlib import Path
import pandas as pd
import logging

class UpdateNspo:

    def __init__(self
        ,jcc_app
        ,source
        ,nspo_path=Path.joinpath(Path(__file__).resolve().parents[2],'documents','nspo_raw.xlsx')
    ):

        self.jcc_app = jcc_app            
        self.source = source
        self.df = pd.read_excel(nspo_path, engine='openpyxl')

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

        # Group by Title / Date & sum Cost Actual + FTE
        # This allows us to use start_year / title as uuid text
        groupby_cols = [col for col in df.columns if col not in ["FTE","Cost Actual"]]
        df = df.groupby(groupby_cols).sum().reset_index()
        
        # Clean titles for master index calculation
        df = standardize_proposal_title(df,'Project Name','cleaned_title')
        
        # Create unique identifier for each proposal
        df['source'] = self.source
        df = master_index(self.source,df,['cleaned_title','Fisc Year','JPL PI'])

        # Preserve raw API data in lookup
        self.lookup = self._lookup_table(df)

        # Standardize column names
        df.rename(columns={
            'Fisc Year': 'start_year'
            ,'Project Name': 'title'
            ,'JPL PI': 'org'
            ,'Sponsor Full': 'sponsor_full'
            ,'Funding Office General': 'program_office_general'}
        ,inplace=True)

        # Set update mode
        df = self._update_scan(df)

        self.df = df

    def _master_table(self):

        master = self.df.copy()

        # Align master and lookup table indices
        self.lookup = self.lookup.loc[self.lookup['master_index'].isin(master['master_index'].unique())]
 
        # Standardize sponsors
        master['sponsor_category_general'] = 'DIRECT'
        master['sponsor_category_specific'] = 'non_nasa'        

        # Set static values
        master[['is_financial_record','has_financial_record']] = 1
        master['tech_flag'] = 1 
        master['last_updated'] = datetime.now()

        # Initialize missing columns to None
        master = self.jcc_app.RdsOps.check_for_table_cols(master,self.jcc_app.master_cols)
        # Subset master columns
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

        Authors = NspoAuthors(authors,self.source)
        self.author_table, self.author_org_table, self.master_org_table = Authors._run_()

    def _participating_orgs(self):
    
        self.participating_orgs = self.author_table[['master_index','directorate','division','section','section_group']].drop_duplicates(keep='first')

    def _yearly_funding(self):

        yearly_funding = self.df.copy()
        
        # Standardize column names
        yearly_funding.rename(columns={'start_year': 'year','Cost Actual': 'yearly_funding', 'FTE': 'yearly_fte'},inplace=True)
        # Subset relevant columns
        self.yearly_funding = yearly_funding[['master_index','year','yearly_funding','yearly_fte']]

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







