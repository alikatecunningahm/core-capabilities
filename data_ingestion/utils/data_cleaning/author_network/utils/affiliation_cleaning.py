from utils.config.open_yaml import open_yaml
from pathlib import Path
import pandas as pd
import yaml
import re

class CleanAffiliation(object):

	def __init__(self,df,affiliation_column):

		self.df = df
		self.affiliation_column = affiliation_column
		self.acronym_path = Path.joinpath(Path(__file__).resolve().parents[4], 'config', 'config.yaml')

	@staticmethod
	def _nasa_grouping(x):

		if re.search('(?i)jet prop.*',x):
			x = "Jet Propulsion Laboratory"
		if re.search('(?i)calif.* instit.*|caltech.*',x):
			x = "Caltech"
		if re.search('(?i)goddard',x):
			x = "Goddard Space Flight Center"
		if re.search('(?i)ames',x):
			x = "Ames Research Center"
		if re.search('(?i)glenn|\bgrc\b',x):
			x = "Glenn Research Center"
		if re.search('(?i)katherine johnson',x):
			x = "Katherine Johnson IV and V Facility"
		if re.search('(?i)johnson space|-jsc',x):
			x = "Johnson Space Center"
		if re.search('(?i)kennedy space',x):
			x = "Kennedy Space Center"
		if re.search('(?i)langely|langley',x):
			x = "Langley Research Center"
		if re.search('(?i)marshall space',x):
			x = "Marshall Space Flight Center"
		if re.search('(?i)michoud assemb*',x):
			x = "Michoud Assembly Facility"
		if re.search('(?i)stennis space',x):
			x = "Stennis Space Center"
		if re.search('(?i)wallops',x):
			x = "Wallops Flight Facility"
		if re.search('(?i)white stands',x):
			x = "White Sands Test Facility"
		return x

	# Map acronyms to appropriate values
	@staticmethod
	def _acronym_handle(x,acronym_dict):

		try:
			acronym = [a for a in acronym_dict.keys() if re.search(rf'\b{a}\b', x) != None][0]
			if acronym:
				x = acronym_dict[acronym]
		except:
			pass

		return x

	@staticmethod
	def _wos_case(x):

		if 'WEB_OF_SCIENCE' in x['master_index']:
			if re.search('^NASA|CALTECH,',x['affiliation']) != None:
				x['affiliation'] = x['affiliation'].split(',')[1]
			else:
				x['affiliation'] = x['affiliation'].split(',')[0]

		return x


	def _standardize(self):

		df = self.df

		df['affiliation'] = df[self.affiliation_column].fillna(value='')

		# Pre Normalization for WoS
		df['affiliation'] = df['affiliation'].str.upper()
		df['affiliation'] = df['affiliation'].str.strip()
		# Map acronyms
		acronyms = open_yaml(self.acronym_path,'affilitionAcronyms')
		df['affiliation']=df['affiliation'].apply(lambda x: self._acronym_handle(x,acronyms))
		# Explicit NASA Center mapping
		df['affiliation'] = df['affiliation'].apply(self._nasa_grouping)
		df = df.apply(lambda x: self._wos_case(x),axis=1)

		# General Normalization
		df['affiliation']=df['affiliation'].str.strip()
		df['affiliation']=df['affiliation'].str.replace('-', ' ')
		df['affiliation']=df['affiliation'].str.replace(r'[^A-Za-z \s]','',regex=True)
		df['affiliation']=df['affiliation'].str.replace(r'(?i)-.+campus$','', regex=True)
		df['affiliation']=df['affiliation'].str.replace(r'(?i)a.*&.*m','',regex=True)
		df['affiliation']=df['affiliation'].str.replace(r'(?i)\bat\b|\band\b|\bthe\b','',regex=True)
		df['affiliation']=df['affiliation'].str.replace(r'(?i)\buniv\b','UNIVERSITY',regex=True)
		df['affiliation']=df['affiliation'].str.replace(r'(?i)\bu\b','UNIVERSITY',regex=True)
		df['affiliation']=df['affiliation'].str.replace('\s+',' ',regex=True)
		df['affiliation']=df['affiliation'].str.strip()
		df['affiliation']=df['affiliation'].str.upper()

		return df













