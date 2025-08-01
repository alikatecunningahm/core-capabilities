from utils.data_cleaning.author_network.utils.name_role_cleaning import AuthorDisambiguation
from utils.data_cleaning.author_network.utils.affiliation_cleaning import CleanAffiliation
from pandarallel import pandarallel
from difflib import SequenceMatcher
from fuzzywuzzy import fuzz
import pandas as pd
import numpy as np
import logging

class TechportAuthors(object):

	"""
	The Techport API does not contain a direct link between authors and affiliations.
	We can assume that the PI(s) are affiliated with the Lead Organization. 
	However, each Co-I may be affiliated with either the Lead Organization, one of the Supporting Organizations, or neither. 
	Therefore, we have a two pronged approach:
		(i): Attempt to fuzzy match the Co-I email to one of Lead Organization/Supporting Organizations (+Organization metadata)
		(ii): If we do not find an adequate match in (i), we attempt to match the Co-I email to the entire list of Organizations present in Techport, at a higher threshold of accuracy. 
	"""

	def __init__(self,df,source):

		self.df = df
		self.source = source
		self.nasa_org_ids = [4946,4941,4893,4860,4947,4853,4905,4852,4854,4816,4881,4859,4883,4884]

	def _pi_authors(self):

		"""
		Extract Principal Investigator Name(s) + Lead Organization
		"""

		if all(col in self.df.columns for col in ['principalInvestigators','leadOrganization.organizationName']):

			# Standardize column names
			df_leading_orgs = self.df.drop(columns={'acronym'})
			df_leading_orgs = df_leading_orgs.rename(columns=
					{'principalInvestigators':'original_name'
					,'leadOrganization.organizationName':'raw_affiliation'
					,'leadOrganization.acronym':'acronym'
					,'leadOrganization.city':'affilCity'
					,'leadOrganization.organizationId':'orgId'}
			)

			# Drop line items with no Leading Org information available
			df_leading_orgs.dropna(subset=['raw_affiliation'],inplace=True)

			# Replace nan values with '' to get rid of float values for fuzzy matching
			df_leading_orgs = df_leading_orgs.replace(np.nan,'')

			# Standardize affiliation
			df_leading_orgs['raw_affiliation'] = df_leading_orgs['raw_affiliation'].str.replace('^.+-\s','',regex=True)

			# Store PI information in separate dataframe for further processing
			df_pi = df_leading_orgs[['master_index','original_name','raw_affiliation']]

			# Create distinct line items for each PI
			df_pi = df_pi.set_index(['master_index','raw_affiliation'])['original_name'].explode().reset_index()

			# Extract PI name from author dictionary
			df_pi['original_name'] = df_pi['original_name'].apply(lambda x: x['fullNameInverted'] if type(x) == dict else x)
			df_pi['role'] = 'PI'

			# Extract org information only for master org / author org tables
			self.df_leading_orgs = df_leading_orgs[['master_index','raw_affiliation','acronym','affilCity','orgId']].drop_duplicates(keep='first')
			self.df_pi = df_pi

		else:
			self.df_leading_orgs = pd.DataFrame()
			self.df_pi = pd.DataFrame()

	@staticmethod
	def extract_email(x):

		"""
		Extract email from coInvestigator dictionary
		"""

		try:
			email = x['primaryEmail'].split("@")[1]
		except:
			email=None

		return email

	@staticmethod
	def split_email(x):
    
		if x.count('.') == 1:
			x = x.split('.')[0]
		elif ((x.count('.') == 2) and ("nasa" not in x)) or ((x.count('.') == 3) and ("nasa" in x)) or ((x.count('.') == 2) and ("edu") in x):
			x = x.split('.')[1]
		elif x.count('.') == 2:
			x = x.split('.')[0]
		elif (x.count('.') == 3) and ("nasa" not in x):
			x = x.split('.')[2]
		else:
			x

		return x

	def _coi_authors(self):

		"""
		Extract Co-I Names/Emails from coInvestigator dictionary
		"""

		if "coInvestigators" in self.df:
			df_cois = self.df[['master_index','coInvestigators']].set_index('master_index')

			# Drop rows with no Co-I information available
			df_cois.dropna(inplace=True)

			# Create distinct line item for each Co-I on proposal
			df_cois = df_cois['coInvestigators'].explode().reset_index()

			# Extract Co-I name from coInvestigator dictionary
			df_cois['original_name'] = df_cois['coInvestigators'].apply(lambda x: x['fullNameInverted'] if type(x) == dict else x)

			# Extract email from coInvestigator dictionary when available
			df_cois['full_email'] = df_cois['coInvestigators'].apply(lambda x: self.extract_email(x))

			df_cois['role'] = 'CO-I'

			# Store Co-I's with email info available/null in separate df's for now
			cois_without_email = df_cois.loc[pd.isnull(df_cois['full_email'])]

			# Attempt to extract most meaningful portion of/standardize Co-I email
			coi_email_table = df_cois.dropna(subset=['full_email'])
			coi_email_table['email'] = coi_email_table['full_email'].apply(lambda x: self.split_email(x))
			coi_email_table['email'] = coi_email_table['email'].str.lower()

			self.cois_without_email = cois_without_email
			self.coi_email_table = coi_email_table

		else:
			self.cois_without_email = pd.DataFrame()
			self.coi_email_table = pd.DataFrame()

	@staticmethod
	def extract_from_dict(x,col):

		try:
			value = x[col]
		except:
			value = ''
		return value
	
	@staticmethod	
	def _construct_acronym(df,affil_column):

		'''
		Create acronym from first letter of each word in raw affiliation column
		'''

		df['constructed_acronym'] = df[affil_column].str.findall(r'\b[a-zA-Z]')
		df['constructed_acronym'] = df['constructed_acronym'].str.join("")

		return df

	def _supporting_orgs(self):

		"""
		Extract Supporting Organization information
		"""
		
		if any(self.df['supportingOrganizations'].notna()):
			df_sup_orgs = self.df[['master_index','supportingOrganizations']].set_index('master_index')

			# Drop rows with no Supporting Org information available
			df_sup_orgs.dropna(inplace=True)

			# Explode list of supporting organization dictionaries
			df_sup_orgs = pd.DataFrame(df_sup_orgs['supportingOrganizations'].explode()).reset_index()

			# Extract Organization Full Name, City, Org ID, and Acronym from supportingOrganizations dictionary
			df_sup_orgs['raw_affiliation'] = df_sup_orgs['supportingOrganizations'].apply(lambda x: self.extract_from_dict(x,'organizationName'))
			df_sup_orgs['raw_affiliation'] = df_sup_orgs['raw_affiliation'].str.replace('^.+-\s','',regex=True)

			df_sup_orgs['affilCity'] = df_sup_orgs['supportingOrganizations'].apply(lambda x: self.extract_from_dict(x,'city'))
			df_sup_orgs['orgId'] = df_sup_orgs['supportingOrganizations'].apply(lambda x: self.extract_from_dict(x,'organizationId'))
			df_sup_orgs['acronym'] = df_sup_orgs['supportingOrganizations'].apply(lambda x: self.extract_from_dict(x,'acronym'))

			self.df_sup_orgs = df_sup_orgs
		else:
			self.df_sup_orgs = pd.DataFrame()

	def _concat_all_orgs(self):
		
		# Concatenate all leading org / suppporting org combos for each master_index
		df_all_orgs = pd.concat([self.df_sup_orgs,self.df_leading_orgs]).reset_index(drop=True)

		if df_all_orgs.shape[0] > 0:
	 		# Standardize Organization Name/Null values
			df_all_orgs = CleanAffiliation(df_all_orgs,'raw_affiliation')._standardize()
			df_all_orgs.fillna(value='',inplace=True)

			# If Acronym is not available in API for given affiliation, construct
			self._construct_acronym(df_all_orgs,'raw_affiliation')

			# Remove "university" from raw_affiliation; it makes email matches too low occasionally
			df_all_orgs['raw_affiliation_cleaned'] = df_all_orgs['raw_affiliation'].str.replace('university','',case=False)

			# Create unique lookup table for Org ID + Raw Affiliation
			self.org_id_lookup = df_all_orgs[['orgId','raw_affiliation']].drop_duplicates(subset=['orgId'],keep='first')
			self.df_all_orgs = df_all_orgs

		else:
			self.df_all_orgs = pd.DataFrame()

	def _build_org_match_lists(self):
		
		"""
		(i) Build a list of all Organization meta-data per master_index/orgId
		(ii) Build a list of all Organization meta-data for entire Techport dataset
		"""

		# (i)
		# Combine affiliation fullName, acronym, city, etc. into list
		master_org_options = self.df_all_orgs
		master_org_options['org_match_list'] = master_org_options[['raw_affiliation','raw_affiliation_cleaned','affilCity','acronym','constructed_acronym']].apply(lambda x: ', '.join(x.str.lower()), axis=1)
		master_org_options['org_match_list'] = master_org_options['org_match_list'].str.split(',')
		
		# Count total num of Organizations per master_index that are NASA Centers
		nasaOrgCountLookup = master_org_options.groupby('master_index')['orgId'].apply(lambda x: (x.isin(self.nasa_org_ids)).sum()).reset_index(name='nasa_org_count')
		master_org_options = master_org_options.merge(nasaOrgCountLookup,how='left',on='master_index')
		
		# Flag individual organizations as NASA Centers
		master_org_options['nasa_flag'] = master_org_options['orgId'].apply(lambda x: 1 if x in self.nasa_org_ids else 0)

		# (ii)
		# De-duplicate on orgId
		all_org_options = master_org_options[['orgId','org_match_list']].drop_duplicates(subset=['orgId'],keep='first')
		all_org_options['dummy_merge_key']=1

		self.master_org_options = master_org_options
		self.all_org_options = all_org_options

	@staticmethod
	def _fuzzy_match(x,match_word,match_list,match_ratio):

		match_dict = {}
		for match in match_list:
			ratio = fuzz.ratio(x[match_word].strip(),match.strip())
			if ratio >= match_ratio:
				match_dict.update({match:ratio})

				max_match = pd.DataFrame(match_dict,index=['match']).T
				best_match = max_match[['match']].idxmax().values[0]
				x['best_match'] = best_match
				x['ratio'] = ratio

		# Otherwise best_match is NaN and sorting below fails
		try:
			best_match
		except:
			x['best_match'] = ''
			x['ratio']=0

		return x

	@staticmethod
	def _nasa_matching(x):
    
		if (x['nasa_org_count'] == 1) and (x['email'] == 'nasa') and (x['nasa_flag'] == 1):

			x['best_match'] = x['raw_affiliation']

		return x

	def _email_master_org_matcher(self):

		"""
		Attempt to match Co-I emails to one of the Lead/Supporting organizations listed for given master_index
		"""

		# One line item per Co-I email / Org / master_index combination 
		org_email_match = self.coi_email_table.merge(self.master_org_options,how='inner',on='master_index')

		# Compare email text to org text; keep matches with fuzz ratio score > 75%
		org_email_match = org_email_match.parallel_apply(lambda x: self._fuzzy_match(x,'email',x['org_match_list'],75),axis=1)
		
		# Sort values by descending order; non '' best_matches & nasa_flag=1 last
		org_email_match = org_email_match.sort_values(by=['master_index','original_name','best_match','nasa_flag'],ascending=True).drop_duplicates(['master_index','original_name'],keep='last')

		# If the best match was an acronym, city, or constructed acronym, we need to join make to the org lookup table to get the full Name
		org_email_match = org_email_match[['master_index','original_name','role','full_email','email','nasa_org_count','nasa_flag','best_match','orgId']].merge(self.org_id_lookup[['orgId','raw_affiliation']],on='orgId')

		#If there is only one NASA Org in a master index group
		#& the Co-I's email contains NASA
		#& the org in this row is a NASA Org, set this org to best match
		org_email_match = org_email_match.apply(lambda x: self._nasa_matching(x), axis=1)

		# If the best_match is still Null, we were not able to match the email to a Lead/Supporting organization with sufficient accuracy
		org_email_match['raw_affiliation'] = org_email_match.apply(lambda x: None if x['best_match']=='' else x['raw_affiliation'],axis=1)

		# Break out emails with matches / emails without a match
		self.coi_email_matched = org_email_match.loc[org_email_match['best_match']!='']
		logging.info(f"Emails with match on first attempt: {self.coi_email_matched.shape}")
		self.coi_email_unmatched = org_email_match.loc[org_email_match['best_match']=='']
		logging.info(f"Emails we were unable to match on first attempt: {self.coi_email_unmatched.shape}")

	def _email_all_org_matcher(self):

		"""
		If we were unable to match the email to one of the Supporting/Lead Organizations, we may be able to match the email to one of the organizations in the ENTIRE techport dataset
		"""
		
		# Get a unique list of emails that are not yet matched to an affiliation
		unique_unmatched_emails = self.coi_email_unmatched[['email']].drop_duplicates(keep='first')
		unique_unmatched_emails['dummy_merge_key']=1

		# Join unmatched emails to all possible Organization meta-data lists
		unique_unmatched_emails = unique_unmatched_emails.merge(self.all_org_options,on='dummy_merge_key')

		# Compare email to all org options; keep best match with score over 90%
		unique_unmatched_emails = unique_unmatched_emails.parallel_apply(lambda x: self._fuzzy_match(x,'email',x['org_match_list'],90),axis=1)
		unique_unmatched_emails = unique_unmatched_emails.sort_values(by=['email','ratio'],ascending=True).drop_duplicates(subset=['email'],keep='last')

		# Join to orgId lookup table
		unique_unmatched_emails = unique_unmatched_emails.merge(self.org_id_lookup[['orgId','raw_affiliation']],on='orgId')

		# If the best_match is STILL blank, we were not able to match the email to any of the organizations in Techports database with sufficient accuracy
		unique_unmatched_emails['raw_affiliation'] = unique_unmatched_emails.apply(lambda x: None if x['best_match']=='' else x['raw_affiliation'],axis=1)

		# Join raw affiliation match back to master_index/name
		unmatched_author_table = self.coi_email_unmatched[['master_index','original_name','role','full_email','email']]
		unmatched_author_table = unmatched_author_table.merge(unique_unmatched_emails,on='email')

		self.coi_email_unmatched = unmatched_author_table

	def _match_author_to_org(self):

		if all(not df.empty for df in [self.df_all_orgs, self.coi_email_table]):

			self._build_org_match_lists()
			self._email_master_org_matcher()
			if not self.coi_email_unmatched.empty:
				self._email_all_org_matcher()
			self.cois_with_email = pd.concat([self.coi_email_matched,self.coi_email_unmatched]).reset_index(drop=True)
		
		else:

			self.cois_without_email = pd.DataFrame()
			self.cois_with_email = pd.DataFrame()

	def _standardize(self):

		# Concatenate PI / CO-I author information & assign author_index 
		df_all_authors = pd.concat([self.df_pi,self.cois_without_email,self.cois_with_email]).reset_index(drop=True)
		
		if not df_all_authors.empty:
			
			# Standardize Organization Name, Author Name, Role
			df_all_authors = CleanAffiliation(df_all_authors,'raw_affiliation')._standardize()
			
			# Instantiate AuthorDisambiguation class
			AuthorName = AuthorDisambiguation(df_all_authors,self.source)
			
			# Fuzzy map TECHPORT names to IKG
			df_all_authors = AuthorName.run_app()

			# Flag authors with affiliations derived from email
			df_all_authors.drop(columns={'email'},errors='ignore',inplace=True)
			df_all_authors.rename(columns={'full_email':'email'},inplace=True)
			df_all_authors['email_derived'] = df_all_authors.apply(lambda x: 1 if ((x['role']=="CO-I") and (pd.notnull(x['affiliation']))) else 0,axis=1)
			
			# Handle site errors where the same name is displayed twice
			df_all_authors = df_all_authors.drop_duplicates(subset=['author_index'],keep='first')
			
			self.df_all_authors = df_all_authors

		else:
			
			self.df_all_authors = pd.DataFrame()

	def _all_author_tables(self):

		if not self.df_all_authors.empty:

			# Author name / role / email
			self.df_author_table = self.df_all_authors[['master_index','author_index','original_name', 'cleaned_name', 'role','badge_number','ikg_flag']].dropna(subset=['author_index'])

			# All author orgs 
			self.df_author_org_table = self.df_all_authors[['author_index','raw_affiliation','affiliation','email_derived']].drop_duplicates(subset=['author_index','affiliation'],keep='first')
			self.df_author_org_table.dropna(subset=['raw_affiliation','affiliation'],inplace=True)

			# Concatenate Leading Org / Supporting Org information
			self.df_master_org_table = self.df_all_orgs[['master_index','raw_affiliation','affiliation']].drop_duplicates(subset=['master_index','affiliation'],keep='first')
			self.df_master_org_table.dropna(subset=['raw_affiliation','affiliation'],inplace=True)
		
		else:

			self.df_author_table = pd.DataFrame()
			self.df_author_org_table = pd.DataFrame()
			self.df_master_org_table = pd.DataFrame()

	def _run_(self):

		pandarallel.initialize(progress_bar=True)

		self._pi_authors()
		self._coi_authors()
		self._supporting_orgs()
		self._concat_all_orgs()
		self._match_author_to_org()
		self._standardize()
		self._all_author_tables()

		return self.df_author_table, self.df_author_org_table, self.df_master_org_table











