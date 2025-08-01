from utils.data_cleaning.general.link_proposal_tasks import link_proposal_to_task
from utils.data_cleaning.general.deduplicate_titles import *
from utils.data_cleaning.general.update_scan import *
from utils.database.rds import _Connect, _RdsOperations
from sqlalchemy.exc import SQLAlchemyError
from utils.config.open_yaml import open_yaml
import pandas as pd
import logging
import os

class JCC_App():

	def __init__(self
		,tag
		,source_list
		,sync_dev_to_prod
		,sync_prod_to_dev
		,update
	):

		self.tag = tag
		self.source_list = source_list
		self.sync_dev_to_prod = sync_dev_to_prod
		self.sync_prod_to_dev = sync_prod_to_dev
		self.update = update
	
	def RdsSetUp(self):

		# Define database based on tag
		rds_db = os.getenv('RDS_DB')

		if self.tag.lower()=="dev":
			self.rds_db = rds_db + "-" + self.tag.lower()
		else:
			self.rds_db = rds_db

		# Define connection to db
		self.rds_connection = _Connect._aws_rds(self.rds_db)

		# Initialize RdsOperations class
		RdsOps = _RdsOperations(self.rds_connection,self.rds_db)
		# Define list of tables in database schema
		RdsOps.define_db_schema()
		# Build dictionary of table names + PK/FKs
		RdsOps.define_schema_keys()

		# Define other vars used in below logic
		self.full_update = os.getenv('FULL_UPDATE')
		self.existing_indices = scan_existing_rows(con=self.rds_connection)
		self.master_cols = RdsOps.table_dct['master']['columns'].copy()
		self.mapping_cols = list(set(RdsOps.table_dct['taxonomy_mapping']['columns'].copy()) | set((RdsOps.table_dct['document_text']['columns'].copy())))
		self.RdsOps = RdsOps

	def _update(self, update_instance, source_name):

		"""
		Attempts to run the update process for a given source until successful completion or a non-recoverable error occurs.

		This function repeatedly tries to execute the _run_ method of the provided update_instance. It handles two main types of exceptions:
		1. SQLAlchemyError: If a database operation fails, it logs the error, attempts to re-establish the database connection, and then retries the update process.
		2. General Exception: For any other exceptions, it logs the error and considers the update attempt as completed to avoid infinite loops. This decision assumes that the error is non-recoverable within the current execution context.

		Parameters:
		- update_instance: An instance of a class that has a _run_ method which performs the update operation. This instance should be specific to the source being updated.
		- source_name: A string representing the name of the source being updated. This is used primarily for logging purposes to identify which source's update process encountered issues.

		The function ensures that the system can recover from specific errors (like database connectivity issues) by re-initializing the database connection and retrying the update process. For other errors, it prevents infinite retry loops by logging the error and stopping further attempts for the current source.
		"""
		success = False
		while not success:
			try:
				update_instance._run_()
				success = True
			except SQLAlchemyError as e:
				logging.info(f"An error occurred while performing database operations for {source_name}: {e}. Re-connecting to database now and trying again.")
				self.rds_connection= _Connect._aws_rds(self.rds_db)
			except NoNewRowsException as e:
				# Explicitly handle NoNewRowsException and log it
				success = True  # Mark as successful to exit loop and proceed to the next source
			except Exception as e:
				success = True  # Assuming you want to continue after any other exception
				logging.info(f"{source_name}: {e}")

	def _run(self):

		from sources.techport import UpdateTechport
		from sources.getfunded import UpdateGetfunded
		from sources.cms import UpdateCms
		from sources.cif import UpdateCif
		from sources.cap import UpdateCap
		from sources.nspo import UpdateNspo
		from sources.techprojects import UpdateTechprojects
		from sources.surp import UpdateSurp
		from sources.jroc import UpdateJroc
		from sources.pdrdf import UpdatePdrdf
		from sources.watchlist import UpdateWatchlist
		from sources.webofscience import UpdateWos
		from sources.rtd import UpdateRtd
		from sources.nsta import UpdateNsta

		self.RdsSetUp()

		# Align DEV data with PROD
		if self.tag.lower() == 'dev':
			if self.sync_dev_to_prod.lower() == 'yes':
				# Before running tests on dev data, ensure prod / dev data is aligned
				self.RdsOps.sync_db(self.tag)

		# Align PROD data with DEV
		if self.tag.lower() == 'prod':
			if self.sync_prod_to_dev.lower() == 'yes':
				self.RdsOps.sync_db(self.tag)

		# Store instances that will be used in dedup-title logic as JCC_App attributes 
		self.techport_instance = UpdateTechport(self, 'TECHPORT')
		self.getfunded_instance = UpdateGetfunded(self, 'GETFUNDED')
		self.cif_instance = UpdateCif(self, 'CIF')
		self.rtd_instance = UpdateRtd(self, 'RTD')
		self.surp_instance = UpdateSurp(self, 'SURP')
		self.cms_instance = UpdateCms(self,'CMS')

		# Map instances to source names
		source_to_instance = {
			'techport': self.techport_instance,
			'getfunded': self.getfunded_instance,
			'cif': self.cif_instance,
			'rtd': self.rtd_instance,
			'surp': self.surp_instance,
			'cms': self.cms_instance,
			'jroc': UpdateJroc(self, 'JROC'),
			'pdrdf': UpdatePdrdf(self, 'PDRDF'),
			'cap': UpdateCap(self, 'CAP'),
			'watchlist': UpdateWatchlist(self, 'WATCHLIST'),
			'nspo': UpdateNspo(self, 'NSPO'),
			'techprojects': UpdateTechprojects(self, 'TECHPROJECTS'),
			'webofscience': UpdateWos(self, 'WEBOFSCIENCE'),
			'nsta': UpdateNsta(self)
		}


		# Identify links between proposals & CMS tasks
		self.tasks_with_linked_proposals = []

		## TODO: add RTD/SURP dcts
		proposal_task_links = [
			{"proposal_source": "getfunded_instance", "proposal_project_col": "project_number", "task_source": "cms_instance"}
		]

		for dct in proposal_task_links:

			link_df = link_proposal_to_task(self, dct["proposal_source"], dct["proposal_project_col"], dct["task_source"])
			self.tasks_with_linked_proposals.append(link_df)
		
		# Concat list of task/proposal link dataframes
		self.tasks_with_linked_proposals = pd.concat(self.tasks_with_linked_proposals, ignore_index=True)

		# Log possible duplicate records across sources
		duplicates_dct = [
			{"source_1": "cif_instance", "source_2": "techport_instance", "db_columns": self.RdsOps.table_dct['cif_techport_duplicates']['columns'], "program_filter": "JPL CIF - specific"},
			{"source_1": "getfunded_instance", "source_2": "techport_instance", "db_columns": self.RdsOps.table_dct['getfunded_techport_duplicates']['columns'], "program_filter": None},
			{"source_1": "rtd_instance", "source_2": "getfunded_instance", "db_columns": self.RdsOps.table_dct['rtd_getfunded_duplicates']['columns'], "program_filter": "RTD - general"},
			{"source_1": "surp_instance", "source_2": "getfunded_instance", "db_columns": self.RdsOps.table_dct['surp_getfunded_duplicates']['columns'], "program_filter": "SURP - general"}
		]

		for dct in duplicates_dct:
			try:
				flag_duplicate_titles(self,dct["source_1"],dct["source_2"],dct["db_columns"],dct["program_filter"])
			except NoNewRowsException as e:
				logging.info(f"Skipping duplicate flagging for {dct['source_1']} and {dct['source_2']} due to no new rows: {e}")
				continue  # Skip this duplicate detection and move on 

		for source in self.source_list:
			if source in source_to_instance:
				self._update(source_to_instance[source], source)

		# Group similar proposals
		group_similar_titles(self.RdsOps,self.rds_connection)



		