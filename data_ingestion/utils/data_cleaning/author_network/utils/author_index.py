import uuid

def create_author_index(df,source):

	# NSPO/TECH_PROJECTS do not contain author name information

	if source in ['NSPO','TECH_PROJECTS']:
		df['uuid_text'] = df['master_index'] + df['role']
	else:
		df['uuid_text'] = df['master_index'] + df['original_name'] + df['role']
	df['author_index'] = df.apply(lambda x: source + '_' + str(uuid.uuid5(uuid.NAMESPACE_DNS,x['uuid_text'])),axis=1)

	return df
