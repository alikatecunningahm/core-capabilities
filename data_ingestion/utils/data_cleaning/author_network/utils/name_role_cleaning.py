from utils.data_cleaning.author_network.utils.author_index import create_author_index
from utils.data_cleaning.author_network.utils.extract_org_levels import extract_orgs
from fuzzywuzzy import process, fuzz
from nameparser import HumanName
from io import StringIO
from tqdm import tqdm
import pandas as pd
import numpy as np
import subprocess
import logging
import re
import os

class AuthorDisambiguation(object):

	def __init__(self,df,source):
		self.df = df
		self.source = source
		self.match_threshold = 90
		self.username = os.getenv('IKG_USERNAME','')
		self.password = os.getenv('IKG_PWD','')

	@staticmethod
	def execute_curl_command(curl_command):

		'''
		:param curl_command: curl command to execute 
		:return: pd dataframe containing curl command output
		'''
		try:
			# Execute the curl command
			output = subprocess.check_output(curl_command, shell=True)
			# Decode the output assuming it's in UTF-8 encoding
			decoded_output = output.decode('utf-8')
			df = pd.read_csv(StringIO(decoded_output))
			return df
		except subprocess.CalledProcessError as e:
			logging.info(f"Error executing curl command: {e}")
			return None

	@staticmethod
	def clean_text(name):

		'''
		Standardize original author name
		:param name: pandas column containing author name
		:return: pandas column with cleaned author name
		'''

		# Name in format F M L
		name = HumanName(name).first + ' ' + HumanName(name).middle + ' ' + HumanName(name).last
		# Remove JPL Org info
		name = re.sub(r'\([^)]+\)', '', name)
		# Remove remaining non-alpha characters
		name = re.sub(r'[^a-zA-Z\s]','', name)
		# Remove double spaces
		name = re.sub(r'\s+',' ', name)
		name = name.strip()
		name = name.title()

		return name

	@staticmethod
	def extract_name(df,column_name):

		'''
		Extract additional aliases from IKG data (F.M. L)
		:param df: pandas Dataframe containing author column
		:param column_name: name of author column
		:return: pandas Dataframe with extracted initial column
		'''    
		# Split the specified column into separate names
		names = df[column_name].str.split()
		# Extract the first name initial if available, or use an empty string otherwise
		first_initial = names.str[0].str[0].fillna('')
		# Extract the last name
		last_name = names.str[-1]
		# Check if there is more than one word in the name
		is_multiple_words = names.apply(len) > 2
		# Extract the middle initial if available, or use an empty string otherwise
		middle_initial = names.str[1].str[0].fillna('')
		# Concatenate the first name initial, middle initial (if available), and last name
		extracted_names = first_initial + (middle_initial.mask(~is_multiple_words, '') + ' ') + last_name
		# Create a new column 'extracted_name' in the dataframe
		df[f'{column_name}_extracted'] = extracted_names
		df[f'{column_name}_extracted'] = df[f'{column_name}_extracted'].fillna(value='')

		return df

	def process_ikg_data(self):

		'''
		Ingest LDAP data from IKG and extract alternative aliases (F.M. L)
		'''

		curl_command = f'''curl --location --request POST "https://soasw.jpl.nasa.gov:443/esp/graphdb/v1/repositories/IKG" --header "Accept: text/csv" --header "Content-Type: application/x-www-form-urlencoded" --user "{self.username}:{self.password}" --data-urlencode "query=PREFIX ikg: <http://semantic.jpl.nasa.gov/ontologies/ikg#> PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#> PREFIX skos: <http://www.w3.org/2004/02/skos/core#> select distinct ?preferred_name ?active ?username ?badge_number ?first_name ?middle_name ?last_name ?preferred_first_name ?preferred_middle_initial ?preferred_last_name ?initials (sample(?email) as ?email_address) ?organization (group_concat(?alt; separator=' | ') as ?aliases) where {{ ?s a ikg:JPL_Person ; rdfs:label ?preferred_name . optional {{ ?s ikg:isActive ?active . }} optional {{ ?s ikg:username ?username . }} optional {{ ?s ikg:badgeNumber ?badge_number . }} optional {{ ?s ikg:firstName ?first_name . }} optional {{ ?s ikg:middleName ?middle_name . }} optional {{ ?s ikg:lastName ?last_name . }} optional {{ ?s ikg:preferredFirstName ?preferred_first_name . }} optional {{ ?s ikg:preferredMiddleInitial ?preferred_middle_initial . }} optional {{ ?s ikg:preferredLastName ?preferred_last_name . }} optional {{ ?s skos:altLabel ?alt . }} optional {{ ?s ikg:email ?email . }} optional {{ ?s ikg:memberOf/ikg:organizationCode ?organization . }} bind(if(bound(?middle_name),concat(substr(?first_name,1,1),substr(?middle_name,1,1),substr(?last_name,1,1)),concat(substr(?first_name,1,1),substr(?last_name,1,1))) as ?initials) }} group by ?s ?preferred_name ?active ?username ?badge_number ?first_name ?middle_name ?last_name ?preferred_first_name ?preferred_middle_initial ?preferred_last_name ?initials ?organization" --data-urlencode "infer=false"'''

		# Pull LDAP data from IKG
		ikg_df = self.execute_curl_command(curl_command)

		# Drop duplicate badge_number records
		ikg_df = ikg_df.drop_duplicates(subset=['badge_number'],keep='first')

		# Construct name (sometimes blank)
		ikg_df.fillna('',inplace=True)
		ikg_df['name'] = ikg_df['first_name'] + ' ' + ikg_df['middle_name'] + ' ' + ikg_df['last_name']

		# Clean preferred name & construct initial + last name alias
		ikg_df['preferred_name'] = ikg_df['preferred_name'].apply(self.clean_text)
		ikg_df['name'] = ikg_df['name'].apply(self.clean_text)
		ikg_df = self.extract_name(ikg_df, 'preferred_name')
		ikg_df = self.extract_name(ikg_df, 'name')

		# Add constructed initial + last name aliases to existing list
		ikg_df['aliases'] = ikg_df['aliases'] + '| ' + ikg_df['preferred_name_extracted'] + ' | ' + ikg_df['name_extracted'] + ' | ' + ikg_df['preferred_name'] + ' | ' + ikg_df['name']		

		# One line item per aliases/badge number combination
		ikg_df = ikg_df.set_index(['badge_number','organization'])['aliases'].str.split("|").apply(pd.Series).stack().reset_index()
		ikg_df.rename(columns={0:'aliases'},inplace=True)
		ikg_df['aliases'] = ikg_df['aliases'].apply(self.clean_text)

		# Cast badge number as float for merge
		ikg_df['badge_number'] = ikg_df['badge_number'].astype('float64')
		# Calculate length of alias - for use in getting most descriptive name match
		ikg_df['alias_length'] = ikg_df['aliases'].str.len()

		self.ikg_df = ikg_df
		self.match_choices = ikg_df['aliases'].unique()

	def fuzzy_match_names(self):
		'''
		Fuzzy match names in data source to names in IKG
		
		:param name: author name
		:param threshold: text similarity threshold at which a match is kept 
		:return: list of dictionaries of format {original_name: matched_name}
		'''

		match_list=[]
		total_iterations = len(self.unique_names)

		with tqdm(total=total_iterations, desc="Matching progress") as pbar:
			for name in self.unique_names:
				# Require higher match threshold for names with format (F. L or F.M. L)
				# i.e. avoid E. Maxwell matching to K. Maxwell
				if len(name.split(" ")[0])<=2:
					threshold = self.match_threshold + 5
				else:
					threshold = self.match_threshold
				matches = process.extractOne(name, self.match_choices, scorer=fuzz.token_sort_ratio, score_cutoff=threshold)
				
				if matches:
					# Store match in dataframe
					match_df = pd.DataFrame({'matched_name': [matches[0]]})
					# Find badge number to get a full list of aliases
					match_df = match_df.merge(self.ikg_df,left_on=['matched_name'],right_on=['aliases'],how='left')
					# Check number of unique badge numbers
					unique_badges = match_df['badge_number'].unique()
					num_badges = len(unique_badges)
					# If more than 1 badge number is associated with this alias, ambiguous results. Keep original name
					if num_badges > 1:
						logging.info(f'{num_badges} possible badge numbers detected for {name}: {unique_badges}. Keep original name due to uncertainty.')
					else:
						badge_number = unique_badges[0]
						aliases = self.ikg_df.loc[self.ikg_df['badge_number']==badge_number].sort_values(by=['alias_length'],ascending=False)
						aliases = aliases.drop_duplicates(subset=['badge_number'],keep='first')
						matched_alias = aliases['aliases'].unique()[0]
						match_list.append(
							{
							'name': name
							,'aliases': matched_alias
							,'badge_number': badge_number
							,'organization': aliases['organization'].unique()[0]
							}
						)
				else:
					logging.info(f'No match found for {name}.')
			
			pbar.update(1)

		self.match_list = pd.DataFrame(match_list)

	@staticmethod
	def extract_ikg_org(df):

		'''
		If org was not present in original data, try and get it from IKG

		:param df: pandas DataFrame with org column
		:return df: pandas DataFrame with IKG org values where applicable
		'''

		# Split out dataframe by null org vs non-null org
		if 'directorate' not in df.columns:
			df['directorate'] = None
		df_wo_org = df.loc[pd.isnull(df['directorate'])]
		df_w_org = df.loc[pd.notnull(df['directorate'])]

		# If there are rows without org data, get from IKG
		if df_wo_org.shape[0] > 0:
			try:
				df_wo_org = extract_orgs(df_wo_org,'organization')
			except:
				logging.info(f"{df_wo_org['directorate'].unique()} - no valid IKG org values found")
				pass

		df = pd.concat([df_wo_org,df_w_org]).reset_index(drop=True)

		return df

	def author_name_standardization(self,df,badge_number):

		# If badge number is present, we can merge directly with ikg_df
		if badge_number:
			df = df.merge(self.ikg_df,how='left',on='badge_number')
			# Sort values by alias and then drop duplicates
			df = df.sort_values(by=['author_index','alias_length'],ascending=False)
			df = df.drop_duplicates(subset=['author_index'],keep='first')

		# If badge number is not present, we need to match name via fuzzy matching
		else:
			# Generate unique list of names in DataFrame
			self.unique_names = df['cleaned_name'].unique()
			# Match each element in unique_name to an element in IKG if possible (>90% threshold)
			self.fuzzy_match_names()
			if self.match_list.shape[0]>0:
				# Merge to get IKG alias matches
				df = df.merge(self.match_list,left_on='cleaned_name',right_on='name',how='left').drop(columns={'name'})
			else:
				logging.info('No LDAP matches found.')
				df['badge_number'] = None

		# If the script is run on a subset of the data there may not be any LDAP matches
		if 'aliases' in df.columns:
			# Fill null org values with ikg org
			df = self.extract_ikg_org(df)

			# Flag IKG matches & full null values with original name
			df['ikg_flag'] = df['aliases'].apply(lambda x: 0 if pd.isnull(x) else 1)
			df['aliases'] = df['aliases'].fillna(value=df['cleaned_name'])

			# Drop and rename to standardize
			df.drop(columns={'cleaned_name'},inplace=True)
			df.rename(columns={'aliases':'cleaned_name'},inplace=True)

		return df

	def author_role_standardization(self):

		'''
		Standardize author role information (CO-I / PI)
		'''

		try:
			# grouping CO-I's 
			# Keep JPL Lead Co-I as separate category (function as PI in some dashboards)
			self.df['role'] = self.df['role'].apply(lambda x: 'CO-I' if re.search('(?<!JPL Lead )(?i)co', x) != None else x)
			# grouping PI's
			# Keep External PI as separate category (sometimes we only want to look at JPL PI's / Lead CO-I's)
			self.df['role'] = self.df['role'].apply(lambda x: 'PI' if ((re.search('(?i)principal|pi',x) != None) and ('Ext Lead' not in x)) else x)
		except:
			self.df['role'] = 'Unknown'

	def run_app(self):

		'''
		(1) Standardize orignal author names
		(2) Fuzzy match list of unique standardized names to IKG
		(3) Obtain distinct alias for each IKG name match
		'''

		df = self.df

		# Clean name text for fuzzy matching w/ IKG
		df['cleaned_name'] = df['original_name'].apply(self.clean_text)
		# Create Author Index
		df = create_author_index(df,self.source)

		# Split out JPL v. External authors
		jpl_authors = df.loc[df['affiliation'].str.lower()=='jet propulsion laboratory']
		non_jpl_authors = df[df['affiliation'].str.lower()!='jet propulsion laboratory']

		# Pull LDAP data from IKG
		self.process_ikg_data()

		if 'badge_number' in df.columns:
			# Cast badge_number as float
			jpl_authors['badge_number']=jpl_authors['badge_number'].replace('',np.nan)
			jpl_authors['badge_number']=jpl_authors['badge_number'].astype('float64')
			# Merge with IKG on badge number 
			jpl_authors_w_badge = jpl_authors.loc[pd.notnull(jpl_authors['badge_number'])]
			jpl_authors_w_badge=self.author_name_standardization(jpl_authors_w_badge,True)
			# Fuzzy match with IKG on name
			jpl_authors_wo_badge = jpl_authors.loc[pd.isnull(jpl_authors['badge_number'])]
			jpl_authors_wo_badge.drop(columns={'badge_number'},inplace=True)
			jpl_authors_wo_badge=self.author_name_standardization(jpl_authors_wo_badge,False)
			self.df = pd.concat([non_jpl_authors,jpl_authors_w_badge,jpl_authors_wo_badge])
		else:
			jpl_authors_wo_badge=self.author_name_standardization(jpl_authors,False)
			non_jpl_authors['ikg_flag']=0 #otherwise ikg_flag will be null for all non-jpl authors
			self.df = pd.concat([non_jpl_authors,jpl_authors_wo_badge])

    	# Standardize author roles
		self.author_role_standardization()

		return self.df