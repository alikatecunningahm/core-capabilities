# imports #
from app import JCC_App
from utils.scrapers.wos_scraper import WosScraper
from utils.scrapers.driver import connect
from utils.data_cleaning.general.create_master_index import *
from utils.data_cleaning.general.update_scan import *
from utils.data_cleaning.taxonomy.rag_mapper import taxonomy_mapping_pipeline
from utils.data_cleaning.author_network.wos_author_network import WosAuthors
from datetime import datetime
from pathlib import Path
import pandas as pd
import logging

class UpdateWos:

    def __init__(self
        ,jcc_app
        ,source
    ):

        self.jcc_app = jcc_app
        self.source = source

    def _scrape_data(self):

        Scraper = WosScraper(driver=connect.define_driver())
        # Scrape data from WOS website and store in dataframe
        self.df = Scraper._run_app()
        # Cache df in case process fails
        self.df.to_csv(Path.joinpath(Path(__file__).resolve().parents[2],'documents','wos_cache.csv'),index=False)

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
        
        # Standardize column names
        df.rename(columns={
                        'Article Title': 'title'
                        ,'Publication Year': 'start_year'
                        ,'Funding Orgs': 'sponsor_full'
                        ,'Abstract': 'abstract'
                    }
        ,inplace=True)
        
        # Create unique identifier for each proposal
        df['source'] = self.source
        df = master_index(self.source,df,['UT (Unique WOS ID)'])
        df = df.drop_duplicates(subset=['master_index'],keep='first')

        # Save raw data in lookup data
        self.lookup=df[['master_index','UT (Unique WOS ID)','Addresses','Author Keywords', 'Keywords Plus','abstract']]

        # Set update mode
        df = self._update_scan(df)

        self.df = df 

    @staticmethod
    def sponsor_category(x):

        if x['sponsor_category_general'] == 'INTERNAL':
            return "jpl_internal"
        elif any(sponsor in x['sponsor_full'] for sponsor in ['NASA', 'National Aeronautics and Space Administration']):
            return "nasa"
        else:
            return "non_nasa"

    def _master_table(self):

        master = self.df.copy()

        # Align master and lookup table indices
        self.lookup = self.lookup.loc[self.lookup['master_index'].isin(master['master_index'].unique())]

        # Standardize sponsor
        master['sponsor_full'].fillna(value='',inplace=True)
        master['sponsor_category_general'] = master['sponsor_full'].apply(lambda x: "INTERNAL" if ("Jet Propulsion Laboratory" in x or "Jpl" in x) else "DIRECT")
        master['sponsor_category_specific'] = master.apply(lambda x: self.sponsor_category(x),axis=1)
        
        # Set static values
        master['is_publication'] = 1
        master['tech_flag'] = 1
        master['last_updated'] = datetime.now()

        # If WOS doesn't contain columns that exist in the master table, initialize them to None
        master = self.jcc_app.RdsOps.check_for_table_cols(master,self.jcc_app.master_cols)
        # Subset to master columns
        self.master = master[self.jcc_app.master_cols]

    def _mapping_table(self):

        """
        Maps Strategic Technology, NASA TA, & JPL TX
        """
        taxonomy = self.df.copy()
        text_cols = ['title'
                    ,'Author Keywords'
                    ,'Keywords Plus'
                    ,'abstract'
                    ,'WoS Categories'
                    ,'Research Areas']
        
        # Maps null values using RAG
        taxonomy, self.tech_keywords = taxonomy_mapping_pipeline(self.jcc_app.RdsOps
                                                                    ,taxonomy
                                                                    ,text_cols
                                                                    ,self.jcc_app.mapping_cols
                                                                )
        
        # Store text in separate table
        self.document_text = taxonomy[['master_index','text','abstract']]
        self.taxonomy = taxonomy.drop(columns={'text','abstract','objective','relevance','approach','significance'})

    def _author_tables(self):

        authors = self.df.copy()

        Authors = WosAuthors(authors,self.source)
        self.author_table, self.author_org_table, self.master_org_table = Authors._run_()

    def _update(self):

        self.jcc_app.RdsOps.update_tables(
            [self.lookup
            ,self.master
            ,self.taxonomy
            ,self.document_text
            ,self.tech_keywords
            ,self.author_table
            ,self.author_org_table
            ,self.master_org_table]
            ,self.source
        )

    def _run_(self):

        logging.info(f'Download data from {self.source}')
        self._scrape_data()
        self._standardize()
        self._master_table()
        self._mapping_table()
        self._author_tables()
        self._update()


























