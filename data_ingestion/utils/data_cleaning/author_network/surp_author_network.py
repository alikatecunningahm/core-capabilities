from utils.data_cleaning.author_network.utils.name_role_cleaning import AuthorDisambiguation
from utils.data_cleaning.author_network.utils.affiliation_cleaning import CleanAffiliation
from utils.data_cleaning.author_network.utils.extract_org_levels import extract_orgs
import pandas as pd

class SurpAuthors(object):

	def __init__(self,df,source):

		self.df = df
		self.source = source

	def _clean_pi_authors(self):

		### Split out PI authors + extract org info
		df_pi = self.df[['master_index','principal_investigator','PIOrg']]

		# Standardize
		df_pi['original_name'] = df_pi['principal_investigator'].apply(pd.Series)['display_name']
		df_pi['raw_affiliation'] = "Jet Propulsion Laboratory"
		df_pi['role'] = 'PI'
		df_pi = extract_orgs(df_pi,'PIOrg')

		self.df_pis = df_pi

	def _clean_internal_coi_authors(self):

		if any(self.df['co_investigators'].map(lambda x: x != [])):
			# Create a new line item for each JPL Co-I
			df_internal_cois = self.df.set_index('master_index')['co_investigators'].explode().reset_index()

			# Set role + affiliation
			df_internal_cois['original_name'] = df_internal_cois['co_investigators'].apply(pd.Series)['display_name']
			df_internal_cois['role'] = 'CO-I'
			df_internal_cois['raw_affiliation'] = 'Jet Propulsion Laboratory'

			# Drop nulls
			df_internal_cois = df_internal_cois.loc[df_internal_cois['original_name']!='']
			df_internal_cois.dropna(subset=['original_name'],inplace=True)

			self.df_internal_cois = df_internal_cois

		else:
			self.df_internal_cois = pd.DataFrame()

	def _clean_external_coi_authors(self):

		if any(self.df['other_investigators'].map(lambda x: x != [])):
			# Create a new line item for each External Co-I
			df_external_cois = self.df.set_index('master_index')['other_investigators'].explode().reset_index()

			df_external_cois['original_name'] = df_external_cois['other_investigators'].apply(pd.Series)['name']
			df_external_cois['role'] = 'CO-I'
			df_external_cois['raw_affiliation'] = df_external_cois['other_investigators'].apply(pd.Series)['affiliation']

			self.df_external_cois = df_external_cois

		else:
			df_external_cois = pd.DataFrame()

	def _standardize(self):

		# Concatenate PI / Co-I Data
		df_all_authors = pd.concat([self.df_pis,self.df_internal_cois,self.df_external_cois])
		# Standardize affiliation data
		df_all_authors = CleanAffiliation(df_all_authors,'raw_affiliation')._standardize()
		# Instantiate AuthorDisambiguation class
		AuthorName = AuthorDisambiguation(df_all_authors,self.source)
		# Fuzzy map SURP names to IKG
		df_all_authors = AuthorName.run_app()

		self.df_all_authors = df_all_authors

	def _all_author_tables(self):

		### Create author table, author org table, and master org table for database
		self.df_author_table = self.df_all_authors[['master_index','author_index','original_name', 'cleaned_name', 'badge_number', 'role','directorate','division','section','section_group','badge_number','ikg_flag']].drop_duplicates(subset=['master_index','author_index'],keep='last')
		self.df_author_org_table = self.df_all_authors[['author_index','raw_affiliation', 'affiliation']].drop_duplicates(subset=['author_index','affiliation'],keep='first')
		self.df_master_org_table = self.df_all_authors[['master_index','raw_affiliation', 'affiliation']].drop_duplicates(subset=['master_index','affiliation'],keep='first')

	def _run_(self):

		self._clean_pi_authors()
		self._clean_internal_coi_authors()
		self._clean_external_coi_authors()
		self._standardize()
		self._all_author_tables()

		return self.df_author_table, self.df_author_org_table, self.df_master_org_table

