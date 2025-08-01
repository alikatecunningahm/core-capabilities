
def extract_orgs(df,org_col):

	df[org_col].fillna(value='',inplace=True)
	# Explicitly cast as str
	df[org_col] = df[org_col].astype('str')
	# Filter out alphanumeric values that are not preceeded by a digit
	df[org_col] = df[org_col].str.replace('(?<![0-9])[A-Za-z]\s','')
	# Strip white space
	df[org_col] = df[org_col].str.strip()
	# Strip multiple spaces
	df[org_col] = df[org_col].str.replace('\s.+','')
	# Correcting edge case
	df[org_col] = df[org_col].str.replace('^.*University.*$','')
	# Extracting Directorate
	df['directorate'] = df[org_col].apply(lambda x: x[0] + 'X' if len(x) > 0 else x)
	# Extracting Division
	df['division'] = df[org_col].apply(lambda x: x[0:2] if 'X' not in x and len(x) > 1 else None)
	# Extracting Section
	df['section'] = df[org_col].apply(lambda x: None if len(x) < 3 else x[0:3])
	# Extracting Group
	df['section_group'] = df[org_col].apply(lambda x: None if len(x) < 4 else x[0:4])

	return df

