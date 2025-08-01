from utils.data_cleaning.author_network.utils.author_index import create_author_index
from utils.data_cleaning.author_network.utils.extract_org_levels import extract_orgs

class NspoAuthors(object):

	def __init__(self,df,source):

		self.df = df
		self.source = source

	def _standardize(self):

		df = self.df

		# No author name information available
		df[['original_name','cleaned_name']] = None 
		# Set author role
		df['role'] = 'PI'
		# Create author index
		df = create_author_index(df,self.source)
		# Standardize org
		df = extract_orgs(df,'org')
		# All proposals are associated with JPL PI's
		df[['raw_affiliation','affiliation']] = 'JET PROPULSION LABORATORY'

		self.all_author_tables = df

	def _all_author_tables(self):

		self.df_author_table = self.all_author_tables[['master_index','author_index','original_name', 'cleaned_name', 'role','section_group','section','division','directorate']].drop_duplicates(keep='first')
		self.df_all_author_orgs = self.all_author_tables[['author_index','raw_affiliation','affiliation']].drop_duplicates(subset=['author_index','affiliation'],keep='first')
		self.df_master_orgs = self.all_author_tables[['master_index','raw_affiliation','affiliation']].drop_duplicates(subset=['master_index','affiliation'],keep='first')

	def _run_(self):

		self._standardize()
		self._all_author_tables()

		return self.df_author_table, self.df_all_author_orgs, self.df_master_orgs

