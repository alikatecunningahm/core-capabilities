from utils.data_cleaning.author_network.utils.name_role_cleaning import AuthorDisambiguation
from utils.data_cleaning.author_network.utils.author_index import create_author_index
from utils.data_cleaning.author_network.utils.extract_org_levels import extract_orgs

class WatchlistAuthors(object):

	def __init__(self,df,source):

		self.df = df
		self.source = source

	def _standardize(self):

		df = self.df

		# Standardize name column
		df.rename(columns={'Project_Manager': 'original_name'},inplace=True)
		# Fill nulls to avoid errors in fuzzy mapping
		df['original_name'].fillna(value='',inplace=True)
		# All authors are "PI's" - really program managers
		df['role'] = ']PI'
		# All tasks are associated with JPL PI's
		df[['raw_affiliation','affiliation']] = 'JET PROPULSION LABORATORY'
		# Standardize org info
		df = extract_orgs(df,'PM_Org')
		# Instantiate AuthorDisambiguation class
		AuthorName = AuthorDisambiguation(df,self.source)
		# Fuzzy map Watchlist names to IKG
		df = AuthorName.run_app()


		self.df_authors = df

	def _all_author_tables(self):

		# Create author table, author org table, and master org table for database
		self.df_author_table = self.df_authors[['master_index','author_index','original_name', 'cleaned_name', 'badge_number', 'role','directorate','division','section','section_group','badge_number','ikg_flag']].drop_duplicates(keep='first')
		self.df_author_orgs = self.df_authors[['author_index','raw_affiliation','affiliation']].drop_duplicates(subset=['author_index','affiliation'],keep='first')
		self.df_master_orgs = self.df_authors[['master_index','raw_affiliation','affiliation']].drop_duplicates(subset=['master_index','affiliation'],keep='first')

	def _run(self):

		# Standardize name, role, & org
		self._standardize()
		self._all_author_tables()

		return self.df_author_table, self.df_author_orgs, self.df_master_orgs

