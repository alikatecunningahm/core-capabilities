import pandas as pd
import logging

class NoNewRowsException(Exception):
    """Exception raised when no new rows are detected."""
    pass

def scan_new_rows(jcc_app,source,df,con):

	if source.lower() in jcc_app.source_list:

		update = jcc_app.update
		full_update = jcc_app.full_update
	else:
		update = 'no'
		full_update = 'no'

	if update.lower()=='yes':
		if full_update.lower()=='no':

			'''
			Identify new indices, i.e. those that are not yet present in the JCC database
			'''

			# All indices in current dataframe
			all_indices = set(df['master_index'].unique())

			# Indices already in the database
			old_indices = set(pd.read_sql(f"select master_index from `master` where source='{source}'", con=con)['master_index'].unique())

			# Find indices that are not already present in database
			new_indices = list(all_indices - old_indices)

			if new_indices:
				logging.info(f"{len(new_indices)} new {source} indices detected.")
				df = df.loc[df['master_index'].isin(new_indices)]

			else:
				logging.info(f'No new {source} rows detected. Proceeding to next data source.')
				raise NoNewRowsException()

	else: 

		'''
		Identify rows that already exist in database
		'''

		df=df.loc[df['master_index'].isin(jcc_app.existing_indices)]

	return df

def scan_existing_rows(con):

	'''
	Identify indices that already exist in JCC database
	'''

	# Indices already in the database
	existing_indices = set(pd.read_sql(f"select master_index from `master`", con=con)['master_index'].unique())

	return existing_indices



