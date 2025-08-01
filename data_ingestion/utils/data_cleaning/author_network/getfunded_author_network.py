from utils.data_cleaning.author_network.utils.name_role_cleaning import AuthorDisambiguation
from utils.data_cleaning.author_network.utils.affiliation_cleaning import CleanAffiliation
from utils.data_cleaning.author_network.utils.extract_org_levels import extract_orgs
import pandas as pd
import re

class GetfundedAuthors(object):

	def __init__(self,df,source):

		self.df = df
		self.source = source

	@staticmethod
	def _explode_authors(df,author_col):

		# Create separate line item for each author
		df = df.set_index('master_index').explode(author_col)
		df = df[author_col].apply(pd.Series).reset_index()

		# Fill nulls for later processing
		df['org'].fillna(value='',inplace=True)

		# Standardize column names
		df.rename(columns={'name':'original_name'},inplace=True)

		return df

	def _coi_authors(self):

		df = self.df.copy()

		if any(df['additional_investigators'].map(lambda x: x != [])):
			# Subset relevant columns
			df = df[['master_index','additional_investigators']]
			df = self._explode_authors(df,'additional_investigators')
			df = df.loc[pd.notnull(df['original_name'])]
			try:
				df.drop(columns={0},inplace=True)
			except:
				pass

			# Split out external vs internal Co-I's
			self.external_cois = df.loc[df['role'].str.lower().str.contains('ext')==True]
			self.internal_cois = df.loc[df['role'].str.lower().str.contains('jpl')==True]

		else:
			self.external_cois=pd.DataFrame()
			self.internal_cois=pd.DataFrame()

	def _pi_authors(self):

		df = self.df.copy()

		# Subset relevant columns
		df = df[['master_index','pi_proposal_lead','pi_org']]
		df = self._explode_authors(df,'pi_proposal_lead')

		# Split out external vs internal PI's
		self.external_pis = df.loc[df['role'].str.lower().str.contains('ext')==True]
		self.internal_pis = df.loc[df['role'].str.lower().str.contains('jpl')==True]

		self.pis = df

	def _standardize(self):

		# Concatenate PI / CO-I author information, assign author_index, and standardize data 
		
		# Process JPL authors 
		jpl_df = pd.concat([self.internal_pis,self.internal_cois]).reset_index(drop=True)
		# Standardize JPL PI/CO-I orgs
		jpl_df = extract_orgs(jpl_df,'org')
		jpl_df['raw_affiliation'] = 'Jet Propulsion Laboratory'

		# Process external PI/Co-I's
		ext_df = pd.concat([self.external_pis,self.external_cois])
		ext_df.rename(columns={'org': 'raw_affiliation'},inplace=True)

		# Add external co-i's prior to affiliation cleaning
		df = pd.concat([jpl_df,ext_df]) 

		# Standardize affiliations
		df = CleanAffiliation(df,'raw_affiliation')._standardize()
		# Instantiate AuthorDisambiguation class
		AuthorName = AuthorDisambiguation(df,self.source)
		# # Fuzzy map PABP names to IKG
		df = AuthorName.run_app()

		self.df_all_authors = df

	def _all_author_tables(self):

		self.df_author_table = self.df_all_authors[['master_index','author_index','original_name', 'cleaned_name', 'badge_number', 'role','directorate','division','section','section_group','badge_number','ikg_flag']].drop_duplicates(keep='first')
		self.df_author_org_table = self.df_all_authors[['author_index','raw_affiliation', 'affiliation']].drop_duplicates(subset=['author_index','affiliation'],keep='first')
		self.df_master_org_table = self.df_all_authors[['master_index','raw_affiliation', 'affiliation']].drop_duplicates(subset=['master_index','affiliation'],keep='first')

	def _run_(self):

		# CO-I authors
		self._coi_authors()
		# PI authors
		self._pi_authors()
		# Concat PI & CO-I info & standardize
		self._standardize()
		self._all_author_tables()

		return self.df_author_table, self.df_author_org_table, self.df_master_org_table
	   

