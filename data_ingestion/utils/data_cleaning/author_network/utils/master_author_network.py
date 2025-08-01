from utils.data_connections.rds import update_tables
from itertools import combinations
import pandas as pd
import uuid

def master_author_net(df):

	df['group_size'] = df.groupby('master_index')['cleaned_name'].transform('size')
	
	df_single_author = df.loc[df['group_size']==1]
	single_author_network = df_single_author[['master_index','cleaned_name']].rename(columns={'cleaned_name':'cleaned_name_1'})
	
	multi_author_network = pd.DataFrame([
		[k, c0, c1] for k, cleaned_name in df.groupby('master_index').cleaned_name
		for c0, c1 in combinations(cleaned_name, 2)]
		, columns=['master_index', 'cleaned_name_1', 'cleaned_name_2'])

	author_network = pd.concat([multi_author_network, single_author_network])

	# Add index to make PK insertion faster
	author_network['uuid_text'] = author_network['master_index'].astype('str') + author_network['cleaned_name_1'].astype('str') + author_network['cleaned_name_2'].astype('str')
	author_network['author_net_index'] = author_network.apply(lambda x: str(uuid.uuid5(uuid.NAMESPACE_DNS,x['uuid_text'])),axis=1)

	return author_network