# imports #
from app import JCC_App
from utils.data_cleaning.general.create_master_index import *
from utils.data_cleaning.general.deduplicate_titles import *
from utils.data_cleaning.general.update_scan import *
from utils.data_cleaning.taxonomy.watchlist_taxonomy import WatchlistTaxonomy
from utils.data_cleaning.taxonomy.rag_mapper import taxonomy_mapping_pipeline
from utils.data_cleaning.author_network.watchlist_author_network import WatchlistAuthors
from datetime import datetime
from pathlib import Path
import pandas as pd
import logging

class UpdateWatchlist:

	def __init__(self
		,jcc_app
		,source
		,watchlist_path=Path.joinpath(Path(__file__).resolve().parents[2],'documents','month_end_watchlist.xlsx')
	):

		self.jcc_app = jcc_app
		self.source = source
		self.month_end_df = pd.read_excel(watchlist_path, sheet_name='Watch List',header=7, engine='openpyxl')

	def _define_fiscal_year(self):

		if datetime.now().month >= 10:
			self.fiscal_year = datetime.now().year + 1
		else:
			self.fiscal_year = datetime.now().year

	def _standardize(self):

		self.month_end_df['FISCAL_YEAR'] = self.fiscal_year
		# Standardize column names
		self.month_end_df.rename(columns={'Technology Thrust Area': 'primary_JPL_ST_L1_Label', 'Task Order Title': 'title','Sponsor':'sponsor_full'},inplace=True)
		self.month_end_df = self.jcc_app.RdsOps.standardize_columns(self.month_end_df)
		# Define source
		self.month_end_df['source'] = self.source

	def _drop_duplicates(self):

		# Read in data the is currently in database
		previous_df = pd.read_sql(f'SELECT * FROM watchlist_lookup',con=self.jcc_app.rds_connection)
		# Remove current FY data to avoid fund duplication
		previous_df = previous_df[previous_df['FISCAL_YEAR']!=self.fiscal_year]
		# Concat new month end & existing data
		df = pd.concat([previous_df,self.month_end_df])
		
		# Clean titles for master index calculation
		df = standardize_proposal_title(df,'title','cleaned_title')

		# Create unique identifier for each proposal
		df['source'] = self.source
		df = master_index(self.source,df,['cleaned_title','FISCAL_YEAR','Task_Order_No'])
				
		# Append ST to Code to match taxonomy mapper
		df['ST_Code'] = df.apply(lambda x: 'ST' + str(int(x['Technology_Thrust_No'])) if pd.notnull(x['Technology_Thrust_No']) else None,axis=1)
		
		# Write new data to database
		df.drop(columns={'cleaned_title'},inplace=True)
		self.jcc_app.RdsOps.update_tables([df],'WATCHLIST')

	def _update_scan(self,df):

		'''
		Apply logic for update settings
		'''

		df = scan_new_rows(jcc_app=self.jcc_app
		,source=self.source
		,df=df
		,con=self.jcc_app.rds_connection)

		return df	

	def _ingest_data(self):

		# Define fiscal year for filtering
		self._define_fiscal_year()
		# Standardize new month end data
		self._standardize()
		# Drop current FY from database
		self._drop_duplicates()
		# Read in updated dataset 
		self.df = pd.read_sql(f'SELECT * FROM watchlist_lookup',con=self.jcc_app.rds_connection)
		# Set update method
		self.df = self._update_scan(self.df)

	def _master_table(self):

		master = self.df.copy()

		# Standardize column names
		master.rename(columns={'FISCAL_YEAR':'start_year'},inplace=True)
		
		# Standardize program
		master['program_office_general'] = self.source

		# Standardize sponsor
		master['sponsor_category_general'] = 'DIRECT'
		master['sponsor_category_specific'] = 'non_nasa'
		
		# Set static values
		master[['is_financial_record','has_financial_record']] = 1
		master['tech_flag'] = 1
		master['last_updated'] = datetime.now()
		
		# Initialize missing columns to None
		master = self.jcc_app.RdsOps.check_for_table_cols(master,self.jcc_app.master_cols)
		# Subset master columns
		master = master[self.jcc_app.master_cols]

		self.master = master

	def _mapping_table(self):

		"""
		Extracts exisiting Strategic Technology Values 
		& maps null JPL Strategic Technology, NASA Technology, JPL Technology, & JPL Science Taxonomies

		"""

		taxonomy = self.df.copy()

		# Standardizes existing Strategic Technology Values
		TaxonomyMapper = WatchlistTaxonomy(db_connection=self.jcc_app.rds_connection
										,df=taxonomy
										,label_col='primary_JPL_ST_L1_Label')
		taxonomy = TaxonomyMapper._run()

		text_cols = ['title','primary_JPL_ST_L1_Label']

		# Maps null values using RAG
		taxonomy, self.tech_keywords = taxonomy_mapping_pipeline(self.jcc_app.RdsOps
                                                                    ,taxonomy
                                                                    ,text_cols
                                                                    ,self.jcc_app.mapping_cols
                                                                )

		# Store text in separate table
		self.document_text = taxonomy[['master_index','text']]
		self.taxonomy = taxonomy.drop(columns={'text','abstract','objective','relevance','approach','significance'})

	def _yearly_funding(self):

		yearly_funding = self.df.copy()

		# Standardize column names
		yearly_funding.rename(columns={'FISCAL_YEAR': 'year', 'Funds_CTD': 'yearly_funding'},inplace=True)
		# Cast as string to remove non-numeric characters
		yearly_funding['yearly_funding'] = yearly_funding['yearly_funding'].astype('str')
		# Remove any non-numeric characters
		yearly_funding['yearly_funding'] = yearly_funding['yearly_funding'].str.replace('[^0-9.]','')
		# Estimate FTE based on funding
		yearly_funding['yearly_fte'] = yearly_funding['yearly_funding'].astype('float64') / 250000
		
		# Subset relevant columns
		self.yearly_funding = yearly_funding[['master_index','year','yearly_funding','yearly_fte']]

	def _author_tables(self):

		authors = self.df.copy()

		Authors = WatchlistAuthors(authors,self.source)
		self.author_table, self.author_org_table, self.master_org_table = Authors._run()

	def _participating_orgs(self):

		self.participating_orgs = self.author_table[['master_index','directorate','division','section','section_group']].drop_duplicates(keep='first')

	def _update(self):

		self.jcc_app.RdsOps.update_tables(
			[self.master
			,self.taxonomy
			,self.document_text
			,self.tech_keywords
			,self.author_table
			,self.author_org_table
			,self.master_org_table
			,self.participating_orgs
			,self.yearly_funding]
			,self.source
		)

	def _run_(self):

		logging.info(f'Reading in {self.source} Excel File')
		logging.info(f'Standardize/Upload {self.source} data')
		self._ingest_data()
		self._master_table()
		self._mapping_table()
		self._yearly_funding()
		self._author_tables()
		self._participating_orgs()
		self._update()
















