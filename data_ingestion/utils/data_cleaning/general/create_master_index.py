import uuid

def master_index(source,df,columns_to_concatenate):

	'''
	Master index is a unique document identifier

	:param source: data source
	:param df: pandas Dataframe with source data
	:param columns_to_concatenate: combination of fields that consitute uniqueness for given source

	::returns:: pandas Dataframe with master_index column added
	'''

	# Create master index for DB
	df['uuid_text'] = df[columns_to_concatenate].astype(str).apply(''.join, axis=1)
	df['master_index'] = df.apply(lambda x: x['source'] + '_' + str(uuid.uuid5(uuid.NAMESPACE_DNS,x['uuid_text'])),axis=1)

	return df