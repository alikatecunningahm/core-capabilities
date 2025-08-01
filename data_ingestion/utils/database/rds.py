"""
This file contains code related to setting up a connection with AWS RDS
and performing common RDS operations
"""
from sqlalchemy import exc, create_engine
from dotenv import load_dotenv
from datetime import datetime
from pathlib import Path
import pandas as pd
import numpy as np
import logging
import yaml
import os
import re

class _Connect:

	"""
	Connects to AWS RDS DB 
	"""

	@staticmethod
	def _aws_rds(rds_db):

		load_dotenv()

		conn_string = f"mysql+pymysql://{os.getenv('RDS_USER')}:{os.getenv('RDS_PWD')}@{os.getenv('RDS_HOST')}:{os.getenv('RDS_PORT')}/{rds_db}?charset=utf8mb4"
		engine = create_engine(conn_string)

		return engine

class _RdsOperations(object):

	def __init__(self,rds_connection,rds_db):

		self.rds_connection = rds_connection
		self.rds_db = rds_db

	@staticmethod
	def standardize_columns(df):

		'''
		Best practice for column name format
		'''

		# Strip excess white space
		df.columns = [str(col).strip() for col in df.columns]

		# Replace spaces with underscores
		df.columns = [str(col).replace(' ','_') for col in df.columns]

		# Replace '#' with no.
		df.columns = [str(col).replace('#','No') for col in df.columns]

		# Remove non-alpha characters 
		df.columns = [re.sub('[^A-Za-z0-9_]', '', str(col)) for col in df.columns]

		return df


	def _is_empty(self,table_name):

		'''
		Checks size of specified database table and throws error if row count is not greater than 0

		:param table_name:  database table name
		:param rds_connection: database connection
		::returns:: boolean recalculate variable indicating whether table needs to be populated
		'''

		recalculate = False

		try:
			
			table = pd.read_sql(f'SELECT EXISTS(SELECT 1 FROM {table_name}) AS has_rows',con=self.rds_connection)
			has_rows = table.loc[table['has_rows']== 1]

			assert has_rows.shape[0] > 0

		except:
			
			logging.info(f'No rows found in {table_name}.')
			recalculate = True

		return recalculate

	def define_db_schema(self):

		"""
		Pulls the full list of tables from the Database Schema (excluding TEMP and BACKUP tables)
		"""

		schema_tables = pd.read_sql(f'SHOW TABLES from `{self.rds_db}`',con=self.rds_connection)[f'Tables_in_{self.rds_db}'].unique()
		schema_tables = [table for table in schema_tables if re.search('BACKUP|TEMP',table)==None]

		self.schema_tables = schema_tables

	def define_schema_keys(self):

		"""
		Build dictionary containing all table names + primary / foreign keys
		"""

		# For each table, define keys and store in dictionary
		table_dct = {}
		for table in self.schema_tables:
			table_dct[table] = {}
			table_dct[table]['table'] = table

			# List of all columns
			table_dct[table]['columns'] = pd.read_sql(f"SHOW COLUMNS FROM {table}", con=self.rds_connection)['Field'].tolist()

			# List of all keys
			primary_keys = pd.read_sql(f"SHOW INDEX FROM `{table}` WHERE Key_name = 'PRIMARY'", con=self.rds_connection)
			foreign_keys = pd.read_sql(f'''
											SELECT 
											    CONSTRAINT_NAME,
											    COLUMN_NAME,
											    REFERENCED_TABLE_NAME,
											    REFERENCED_COLUMN_NAME
											FROM
											    INFORMATION_SCHEMA.KEY_COLUMN_USAGE
											WHERE	
												TABLE_NAME = '{table}'
											    AND REFERENCED_TABLE_NAME IS NOT NULL;
										'''
										,con=self.rds_connection
										)

			# Foreign keys + foreign key table reference
			try:
				table_dct[table]['fks'] = foreign_keys['COLUMN_NAME'].tolist()[0]
				table_dct[table]['fk_reference'] = foreign_keys['REFERENCED_TABLE_NAME'].tolist()[0]
			except:
				table_dct[table]['fks'] = None
				table_dct[table]['fk_reference'] = None

			# Primary keys
			try:
				pks = primary_keys.loc[primary_keys['Non_unique'] == 0]['Column_name'].tolist()
				if len(pks)==1:
					pks=pks[0]
				table_dct[table]['pks']=pks
			except:
				table_dct[table]['pks'] = None

		self.table_dct = table_dct
		return self.table_dct
	
	def compare_columns(self,db_table,df):
		'''
		Method to determine link between DataFrame and database table w/o use of a static config file
		:param db_table: Name of table in database
		:param df: pandas DataFrame
		:return: pandas DataFrame with name attribute assigned to the correct db table via column comparison
		'''
		
		db_columns = self.table_dct[db_table]['columns']
		df_columns = df.columns

		common_elements = set(db_columns) & set(df_columns)
		db_missing_elements = any(elem not in db_columns for elem in df_columns)

		'''
		If the DataFrame and db table contain at least 3 of the same columns
		and the DataFrame does not contain any columns that are not in the db table,
		the DataFrame and db table are linked
		'''

		if (len(common_elements) >= 3 or (len(df_columns)<3 and len(common_elements)==2)) and not db_missing_elements:
			df.name = db_table

		return df

	def define_schema_columns(self,df):

		'''
		Add "name" attribute to DataFrame (should match corresponding table name)
		'''

		for table in self.schema_tables:
			df=self.compare_columns(table,df)

		return df

	def sync_db(self,sync):

		if sync.lower()=="dev":
			sync_from="prod"
			sync_db=self.rds_db.split("-")[0]
		elif sync.lower()=="prod":
			sync_from="dev"
			sync_db=self.rds_db+"-dev"

		# Truncate existing tables without getting foreign key errors
		self.rds_connection.execute("SET FOREIGN_KEY_CHECKS=0")

		for table in self.table_dct.keys():
			# We don't want to ever truncate legacy values!
			if "legacy" not in table:
				table_check = pd.read_sql(f"SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = '{self.rds_db}' AND TABLE_NAME = '{table}' LIMIT 1;",con=self.rds_connection)
				if table_check.empty:
					logging.info(f'{table} does not exist in {self.rds_db}. Creating table like {sync_db}.{table}')
					self.rds_connection.execute(f"CREATE table `{table}` like {sync_db}.{table};")

				logging.info(f"Truncating {sync} `{self.rds_db}`.`{table}`")
				self.rds_connection.execute(f"TRUNCATE {table}")

				logging.info(f"Copying {sync_from} data into `{self.rds_db}.{table}`")
				self.rds_connection.execute(f"INSERT INTO `{table}` SELECT * FROM `{sync_db}`.`{table}`")

	@staticmethod
	def check_for_table_cols(df, cols):
		"""
		Verify that all necessary columns exist in table before writing to DB.
		"""
		# Find missing columns
		missing_cols = [col for col in cols if col not in df.columns]
		
		# Create a DataFrame with these missing columns, filled with None
		if missing_cols:
			missing_df = pd.DataFrame({col: [None] * len(df) for col in missing_cols}, index=df.index)
			
			# Concatenate the original DataFrame with the missing columns DataFrame
			df = pd.concat([df, missing_df], axis=1)
			
		return df

	def on_duplicate_update(self,db_table,table_columns,pk,fk):

		""" Updates specified column values on duplicate keys, otherwise ignores """

		from_table = f"{db_table}_TEMP"

		logging.info(f'Before pushing {from_table} (TMP) to {db_table}, create backup table of {db_table} if it does not already exist.')
		try:
			self.rds_connection.execute(f'CREATE TABLE IF NOT EXISTS {db_table}_BACKUP LIKE {db_table}')
			logging.info(f'Truncate backup table ({db_table}_BACKUP) if it already exists.')
			self.rds_connection.execute(f'TRUNCATE {db_table}_BACKUP')
			logging.info(f'Insert data into {db_table}_BACKUP from {db_table}')
			self.rds_connection.execute(f'INSERT INTO {db_table}_BACKUP SELECT * FROM {db_table}')
		except:
			logging.info('Table does not exist yet, cannot create backup table.')

		logging.info(f'Insert data from {from_table} to {db_table}. On duplicate key, update values.')

		# Define non-key columns
		keys = []
		keys.append(pk)
		keys.append(fk)

		non_key_columns = [col for col in table_columns if col not in keys]
		
		# Define generic sql statement that updates non-key column
		set_statements = ', '.join(f"`{db_table}`.`{col}` = t.`{col}`" for col in non_key_columns)

		generic_update_command = f"""
		INSERT INTO {db_table}
		SELECT * FROM {from_table} AS t
		ON DUPLICATE KEY UPDATE
		{set_statements}
		"""

		# Execute command
		self.rds_connection.execute(generic_update_command)

	def update_tables(self,df_list,source=''):

		for df in df_list:
			df = self.define_schema_columns(df)
			for table in self.schema_tables:
				if df.name==table:
					logging.info(f'Populating {source} {table} table.')
					db_table=table
					table_columns=self.table_dct[table]['columns']
					pk=self.table_dct[table]['pks']
					fk=self.table_dct[table]['fks']
					fk_reference=self.table_dct[table]['fk_reference']

			# Standardize column list
			try: 
				existing_df_columns = pd.read_sql(f"""SELECT * FROM {db_table}""",con=self.rds_connection).columns
				df = self.check_for_table_cols(df,existing_df_columns)
				# Make sure columns are in the same order as permanent table
				df = df[existing_df_columns]
			except exc.SQLAlchemyError:
				logging.info('Error importing existing columns. Table may not exist yet')
				
			# Store all data in temporary table
			df.to_sql(f'{db_table}_TEMP',con=self.rds_connection,if_exists='replace',index=False)

			if fk:
				# Alter temporary table to include correct primary / foreign keys
				self.rds_connection.execute(f"""ALTER TABLE {db_table}_TEMP MODIFY {fk} varchar(255) NOT NULL""")
				self.rds_connection.execute(f"""ALTER TABLE {db_table}_TEMP ADD CONSTRAINT FOREIGN KEY ({fk}) REFERENCES {fk_reference}({fk})""")

			if pk:
				if isinstance(pk,list):
					for key in pk:
						self.rds_connection.execute(f"""ALTER TABLE {db_table}_TEMP MODIFY `{key}` varchar(255) NOT NULL""")

					self.rds_connection.execute(f"ALTER TABLE {db_table}_TEMP ADD PRIMARY KEY({', '.join([key for key in pk[:-1]])}, {pk[-1]})")
				else:

					self.rds_connection.execute(f"""ALTER TABLE {db_table}_TEMP MODIFY {pk} varchar(255) NOT NULL""")
					self.rds_connection.execute(f"""ALTER TABLE {db_table}_TEMP ADD CONSTRAINT PRIMARY KEY ({pk})""")

			self.on_duplicate_update(db_table,table_columns,pk,fk)





