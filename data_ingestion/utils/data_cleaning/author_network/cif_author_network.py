from utils.data_cleaning.author_network.utils.name_role_cleaning import AuthorDisambiguation
from utils.data_cleaning.author_network.utils.extract_org_levels import extract_orgs

class CifAuthors(object):

	def __init__(self,df,source):

		self.df = df
		self.source = source

	def _standardize(self):

		df = self.df

		# Standardize author column name
		df.rename(columns={'PI':'original_name'},inplace=True)
		# Set author role
		df['role'] = 'PI'
		# All proposals are by JPL PI's
		df[['raw_affiliation','affiliation']] = 'JET PROPULSION LABORATORY'
		# Standardize org
		df = extract_orgs(df,'Org')
		# Instantiate AuthorDisambiguation class
		AuthorName = AuthorDisambiguation(df,self.source)
		# Fuzzy map CIF names to IKG
		df = AuthorName.run_app()

		self.all_author_tables = df

	def _all_author_tables(self):

		self.df_author_table = self.all_author_tables[['master_index','author_index','original_name', 'cleaned_name', 'badge_number', 'role','directorate','division','section','section_group','badge_number','ikg_flag']].drop_duplicates(keep='first')
		self.df_all_author_orgs = self.all_author_tables[['author_index','raw_affiliation','affiliation']].drop_duplicates(subset=['author_index','affiliation'],keep='first')
		self.df_master_orgs = self.all_author_tables[['master_index','raw_affiliation','affiliation']].drop_duplicates(subset=['master_index','affiliation'],keep='first')

	def _run_(self):

		self._standardize()
		self._all_author_tables()

		return self.df_author_table, self.df_all_author_orgs, self.df_master_orgs

