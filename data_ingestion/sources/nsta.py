from app import JCC_App
from pathlib import Path
import pandas as pd
import logging

class UpdateNsta: 

	def __init__(self
		,jcc_app
		,nsta_path = Path.joinpath(Path(__file__).resolve().parents[2],'documents','nsta_needs.xlsx')
	):

		self.jcc_app = jcc_app
		self.df = pd.read_excel(nsta_path, engine='openpyxl',header=1)

	def split_directorates(self):

		df = self.df.copy()

		df['Directorate'] = df['Directorate'].str.replace(', ','/')

		# New line item for each directorate listed
		df = df.reset_index()
		df_dir = pd.DataFrame(df.set_index('index')['Directorate'].str.split('/').explode())
		df_dir.rename(columns={'Directorate':'Directorate_Split'},inplace=True)

		# Count the number of directorates listed for each NSTA Need
		df_dir['dir_count'] = df_dir.groupby('index').agg('count')
		# Calculate weighting that should be applied to each count
		df_dir['dir_pct'] = df_dir.apply(lambda x: (1/x['dir_count']),axis=1) 

		df_dir.drop(columns={'dir_count'},inplace=True)
		df = df.merge(df_dir,on='index')

		self.df = df

	def _standardize_strategic_tech(self):

		df = self.df.copy()

		# Filter on most recent version of Strategic Technology
		self.st_codes = self.jcc_taxonomy_codes.loc[(self.jcc_taxonomy_codes['Taxonomy']=='ST')]
		self.st_codes = self.st_codes.loc[self.st_codes['year']==self.st_codes['year'].max()]

		# Standardize ST Code to match DB values
		df['JPL Thrust Area'] = 'ST' + df['JPL Thrust Area'].astype('str')

		# Join Strategic Technology Codes to Taxonomy Code Table
		df = df.merge(self.jcc_taxonomy_codes,left_on='JPL Thrust Area',right_on='Code',how='left').rename(columns={'JPL Thrust Area': 'ST_Code', 'Label': 'ST_Label'})
		df.drop(columns={'Code','Taxonomy','year'},inplace=True)

		self.df = df

	def _standardize_jpl_tech(self):

		df = self.df.copy()

		# Filter on most recent version of JPL Technology
		self.jpl_codes = self.jcc_taxonomy_codes.loc[(self.jcc_taxonomy_codes['Taxonomy']=='JPL')]
		self.jpl_codes = self.jpl_codes.loc[self.jpl_codes['year']==self.jpl_codes['year'].max()]
		self.jpl_codes.drop(columns={'Taxonomy'},inplace=True)

		# Separate Code from Label
		df['JPL_Taxonomy_Code'] = df['JPL Taxonomy'].str.split(' ',expand=True)[0]
		df['JPL_Taxonomy_Label'] = df['JPL Taxonomy'].str.split(' ',n=1,expand=True)[1]
		# Remove leading zeros
		df['JPL_Taxonomy_Code'] = df['JPL_Taxonomy_Code'].str.replace('^0','')

		# Split JPL taxonomy code into each taxonomy level
		jpl_tx_codes = df['JPL_Taxonomy_Code'].str.split('.',expand=True)

		for i in range(1,5):
			if i > 1:
				df[f'JPL_TX_L{i}_Code'] = df[f'JPL_TX_L{i-1}_Code'] + '.' + jpl_tx_codes[i-1]
			else:
				# Create a new column for each code level
				df[f'JPL_TX_L{i}_Code'] = jpl_tx_codes[i-1]

			# Join JPL Technology Codes to Taxonomy Code Table 
			df = df.merge(self.jcc_taxonomy_codes[['Code','Label']],left_on=f'JPL_TX_L{i}_Code',right_on='Code',how='left')
			df[f'JPL_TX_L{i}_Label'] = df['Label']
			df.drop(columns={'Code','Label'},inplace=True)

		self.df = df

	def _standardize_taxonomy(self):

		# Read in Taxonomy Code table from JCC db
		self.jcc_taxonomy_codes = pd.read_sql('select * from taxonomy_codes',con=self.jcc_app.rds_connection)

		self._standardize_strategic_tech()
		self._standardize_jpl_tech()

	def count_opportunity_gaps(self,yr_col,yr_value):
	    
	    yr_df = self.df.copy()

	    yr_df[yr_col] = yr_df[yr_col].str.replace('/', ', ')
	    yr_df[yr_col] = yr_df[yr_col].str.replace(';', ', ')

	    yr_df['count'] = yr_df[yr_col].str.count(',') + 1
	    
	    # Flag column by null vs non null opportunity column (null = gap, non-null = opportunity)
	    yr_df['Flag'] = yr_df[yr_col].apply(lambda x: 'gap' if pd.isnull(x) else 'filled')
	    yr_df['count'].fillna(value=1,inplace=True)
	    yr_df['count'] = yr_df['count'] * yr_df['dir_pct']
	    yr_df['Time'] = yr_value

	    # Add an additional gap per filled opportunity
	    filled_df = yr_df.loc[yr_df['Flag']=='filled']
	    filled_df['count'] = yr_df['dir_pct']
	    filled_df['Flag'] = "gap"
	    filled_df[yr_col] = None
	    filled_df['gap_type'] = "manually added"

	    yr_df = pd.concat([yr_df,filled_df])
	    yr_df.rename(columns={yr_col: 'Opportunity Name'},inplace=True)
	                
	    return yr_df

	def _run_(self):

		logging.info(f'Running NSTA update')
		# Split directorates
		self.split_directorates()

		# Extract & clean Strategic / JPL Technology
		self._standardize_taxonomy()

		# Count opportunities / opportunity gaps for each year
		df_3yrs = self.count_opportunity_gaps('3 years',2026).reset_index(drop=True)
		df_5yrs = self.count_opportunity_gaps('5 years',2028).reset_index(drop=True)
		df_7yrs = self.count_opportunity_gaps('7 years',2030).reset_index(drop=True)

		df = pd.concat([df_3yrs, df_5yrs, df_7yrs])

		df.drop(columns={'3 years','5 years','7 years'},inplace=True)
		df.to_sql('nsta_needs',con=self.jcc_app.rds_connection,if_exists='replace',index=False)



