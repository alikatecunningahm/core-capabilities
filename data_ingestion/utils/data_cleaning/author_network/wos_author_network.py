from utils.data_cleaning.author_network.utils.name_role_cleaning import AuthorDisambiguation
from utils.data_cleaning.author_network.utils.affiliation_cleaning import CleanAffiliation
from utils.data_cleaning.author_network.utils.author_index import create_author_index
from utils.data_cleaning.author_network.utils.extract_org_levels import extract_orgs
import pandas as pd
import re

class WosAuthors(object):

	def __init__(self,df,source):

		self.df = df
		self.source = source

	def _initial_standardize(self):

		# Standardize author column name
		self.df.rename(columns={'Addresses': 'raw_affiliation','Author Full Names':'original_name'},inplace=True)
		self.df = self.df.set_index('master_index')
		self.df['raw_affiliation'].fillna(value='',inplace=True)
		self.df = self.df.apply(lambda x: self._check_address_format(x),axis=1)

	def split_orgs(self):

		# Remove white space
		self.df_ft1['raw_affiliation'] = self.df_ft1['raw_affiliation'].str.strip()
		# Split authors + associated affiliation into separate line items
		self.df_ft1 = self.df_ft1['raw_affiliation'].str.split(pat=r'\]|\[',expand=True).stack().reset_index()
		# Cleaving off edge case
		self.df_ft1 = self.df_ft1[self.df_ft1[0]!=''].reset_index()
		# On split a separate line item is created for affiliation (n+1 from the authors associated with the affiliation)
		self.df_ft1['raw_affiliation'] = self.df_ft1[0].shift(-1)
		self.df_ft1.set_index('level_1',inplace=True)
		# Odd line items are associated with affiliations
		self.df_ft1 = self.df_ft1[self.df_ft1.index % 2 != 0]
		# 0 = authors. This is creating a new line item for each author associated with a given affiliation (there is often more than one author)
		self.df_ft1 = self.df_ft1.set_index(['master_index','raw_affiliation'])[0].str.split(';',expand=True).stack().reset_index()
		self.df_ft1.rename(columns={0: 'original_name'},inplace=True)

	@staticmethod
	def _pi_coi_split(df):

		df_pis = df.copy() 
		df_pis = df.groupby('master_index')['original_name'].first().reset_index()
		df_pis['role'] = "PI"
		df = df.merge(df_pis,on=['master_index','original_name'],how='left')
		# Remaining authors are co-i's
		df['role']=df['role'].fillna(value='CO-I')

		return df

	def _format_case_1(self):
    
		self.df_ft1 = self.df.loc[self.df['address_type']=='multiple']
		self.split_orgs()
		# First author in group is PI
		self.df_ft1 = self._pi_coi_split(self.df_ft1)
		self.df_ft1.drop(columns={'level_2'},inplace=True)

	@staticmethod
	def _len_check(x):
		return len(x)

	def _check_lists(self,list_columns):

		for column in list_columns:
			column_ft=column.lower().replace(' ','_')
			len_column_name = f"len_{column_ft}"
			self.df_ft2[column]=self.df_ft2[column].str.split(';')
			self.df_ft2[len_column_name]=self.df_ft2[column].apply(lambda x: self._len_check(x))

	@staticmethod
	def _check_address_format(x):
		if re.search('\[',x['raw_affiliation']) == None:
			x['address_type'] = "single"
		else:
			x['address_type'] = "multiple"

		return x

	def _len_categorization(self):
		self._check_lists(['original_name','raw_affiliation'])
		self.df_ft2['list_len_comp'] = self.df_ft2.apply(lambda x: "equal" if x['len_original_name']==x['len_raw_affiliation'] else "unbalanced",axis=1)

	def _format_case_2_filter(self):

		self.df_ft2 = self.df.loc[self.df['address_type']=='single']
		self._len_categorization()

	def _format_case_2_eq(self):

		df_ft2_eq = self.df_ft2.copy()
		df_ft2_eq = df_ft2_eq.loc[df_ft2_eq['list_len_comp']=='equal']
		df_ft2_eq = df_ft2_eq.explode(['original_name','raw_affiliation'])
		df_ft2_eq = self._pi_coi_split(df_ft2_eq)
		self.df_ft2_eq=df_ft2_eq

	def _format_case_2_uneq_filter(self):

		df_ft2_uneq = self.df_ft2.copy()
		df_ft2_uneq = df_ft2_uneq[df_ft2_uneq['list_len_comp']=='unbalanced']
		df_ft2_uneq = df_ft2_uneq[['original_name','raw_affiliation']]
		self.df_ft2_uneq = df_ft2_uneq

	def _format_case_2_uneq_authors(self):

		df_ft2_uneq_authors = self.df_ft2_uneq.copy()
		df_ft2_uneq_authors = df_ft2_uneq_authors.explode('original_name')
		df_ft2_uneq_authors = self._pi_coi_split(df_ft2_uneq_authors)
		df_ft2_uneq_authors['raw_affiliation'] = df_ft2_uneq_authors.apply(lambda x: x['raw_affiliation'][0] if x['role']=='PI' else None,axis=1)
		self.df_ft2_uneq_authors = df_ft2_uneq_authors

	def _format_case_2_uneq_affils(self):

		df_ft2_uneq_affils = self.df_ft2_uneq.copy()
		df_ft2_uneq_affils = df_ft2_uneq_affils.explode('raw_affiliation')
		df_ft2_uneq_affils = df_ft2_uneq_affils[['raw_affiliation']].reset_index()
		self.df_ft2_uneq_affils = df_ft2_uneq_affils

	def _format_case_2(self):

		self._format_case_2_filter()
		self._format_case_2_eq()
		self._format_case_2_uneq_filter()
		self._format_case_2_uneq_authors()
		self._format_case_2_uneq_affils()

	def _standardize_cases(self):

		# Combine all format scenarios
		df_all_tables = pd.concat([ self.df_ft1,self.df_ft2_eq,self.df_ft2_uneq_authors,self.df_ft2_uneq_affils])
		df_all_tables.fillna(value='',inplace=True)
		# Clean affiliaton for author disambiguation
		df_all_tables = CleanAffiliation(df_all_tables,'raw_affiliation')._standardize()
		# Instantiate AuthorDisambiguation class
		AuthorName = AuthorDisambiguation(df_all_tables,self.source)
		# Fuzzy map WOS names to IKG
		df_all_tables = AuthorName.run_app()
		self.df_all_tables = df_all_tables

	# Standardize name + role

	def _all_author_tables(self):

		# Filter out roles without author information 
		df_all_tables = self.df_all_tables.loc[self.df_all_tables['role'].str.lower()!='unknown']
		self.df_authors = df_all_tables[['master_index','author_index','original_name', 'cleaned_name', 'badge_number', 'role','directorate','division','section','section_group','badge_number','ikg_flag']].drop_duplicates(subset=['master_index','author_index'],keep='first')
		# Filter out rows without affiliation information
		df_orgs = df_all_tables.loc[df_all_tables['raw_affiliation']!='']
		df_orgs = df_all_tables.loc[df_all_tables['affiliation']!='']
		self.df_all_author_orgs = df_orgs[['author_index','raw_affiliation','affiliation']].drop_duplicates(subset=['author_index','affiliation'],keep='first')
		self.df_master_orgs = df_orgs[['master_index','raw_affiliation','affiliation']].drop_duplicates(subset=['master_index','affiliation'],keep='first')

	def _run_(self):

		self._initial_standardize()
		self._format_case_1()
		self._format_case_2()
		self._standardize_cases()
		self._all_author_tables()

		return self.df_authors, self.df_all_author_orgs, self.df_master_orgs

