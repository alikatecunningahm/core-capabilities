import pandas as pd

def flag_manual_tax(x,RdsOps):

	''' 
	Determines whether a taxonomy value existed in raw data (entered by author)
	
	:param x: row of pandas Dataframe
	:param db_connection: database connection object

	::returns:: pandas Dataframe
	'''

	# Read in all _Check suffix columns from taxonomy table
	check_columns = pd.read_sql(f"""SELECT COLUMN_NAME
									FROM INFORMATION_SCHEMA.COLUMNS
									WHERE TABLE_NAME = 'taxonomy_mapping'
										AND TABLE_SCHEMA = '{RdsOps.rds_db}'
										AND COLUMN_NAME LIKE '%%Check%%'"""
								,con=RdsOps.rds_connection
							)

	# Check whether each base column is not null (if so, we know this label existed in raw data)
	for check_col in check_columns['COLUMN_NAME'].tolist():
		base_col = check_col.replace('Check','Code')
		
		if pd.notnull(x[base_col]):
			x[check_col] = "MANUAL"
		else:
			x[check_col] = "MAPPER"

	return x