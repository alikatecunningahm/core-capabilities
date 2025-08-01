from openai import APIConnectionError, APITimeoutError, BadRequestError, InternalServerError, RateLimitError, UnprocessableEntityError
from langchain_core.messages import SystemMessage
from utils.data_cleaning.taxonomy.utils.flag_manual_taxonomy import flag_manual_tax
from langchain.agents.agent_toolkits import create_conversational_retrieval_agent
from utils.data_cleaning.taxonomy.utils.tech_keywords import *
from utils.data_cleaning.taxonomy.utils.text_column import *
from langchain_community.document_loaders import DataFrameLoader
from langchain.agents.agent_toolkits import create_retriever_tool
from langchain_community.vectorstores import FAISS
from utils.llms.token_counter import token_check
from langchain.schema import HumanMessage
from utils.llms.azure import AzureSetUp
from utils.config.open_yaml import open_yaml
import concurrent.futures
import pandas as pd
import logging
import tiktoken
import azure
import time
import re
import os

class RAGMapper:
	def __init__(self
		,rds_connection
		,mapping_cols
		,df
		,text_cols
		,taxonomy_specific
		,taxonomy_code
		,taxonomy_levels
	):
		'''
		:param rds_connection: database connection
		:param mapping_cols: columns in taxonomy mapping table of database
		:param df: pandas Dataframe
		:param text_cols: list of columns containing relevant text for taxonomy mapping
		:param taxonomy_specific: taxonomy ORG + year (i.e. JPL-Technology-2021)
		:param taxonomy_code: two letter code for taxonomy (i.e. TX, JX)
		:param taxonomy_levels: number of hierarchical levels in the taxonomy
		:param prompt: llm prompt tailored to given taxonomy
		'''
		self.rds_connection = rds_connection
		self.mapping_cols = mapping_cols
		self.df = df
		self.text_cols = text_cols
		self.taxonomy_specific = taxonomy_specific
		self.taxonomy_general = taxonomy_specific.split('-')[0]
		self.taxonomy_code = taxonomy_code
		self.taxonomy_levels = taxonomy_levels
		self.openai_token_limit = int(os.getenv('OPENAI_TOKEN_LIMIT'))
		self.prompt = open_yaml(Path.joinpath(Path(__file__).resolve().parents[3],'config','taxonomy_mapper_rag_prompts.yaml'), taxonomy_specific)
		self.prefix_dct = {1: 'primary', 2: 'secondary', 3: 'tertiary', 4: 'quaternary'}

	def _reshape_taxonomy_codes(self):

		''' 
		:: Reshapes taxonomy codes for ingestion into vector db ::

		:returns: pd dataframe with a `text` column that concatenates the labels for all levels of each taxonomy
		
		'''

		# Read in codes/labels for specific taxonomy/year
		taxonomy_codes = pd.read_sql(f'select * from taxonomy_codes where Taxonomy="{self.taxonomy_specific}"',con=self.rds_connection)
		taxonomy_codes['taxonomy_level'] = taxonomy_codes['Code'].str.count(r'\.') + 1

		# Initialize empty dataframe
		df = pd.DataFrame()

		# If technoloy codes are not hierarchical, like JPL Strategic Technology, we don't need to derive parent/child codes
		if self.taxonomy_levels > 1:
			# Iterate through each level of the taxonomy & merge parent/child
			for i in range(1,self.taxonomy_levels):
				code_level_parent = taxonomy_codes.loc[taxonomy_codes['taxonomy_level']==i]
				code_level_child = taxonomy_codes.loc[taxonomy_codes['taxonomy_level']==i+1]

				code_level_parent = code_level_parent.rename(columns={'Code':f'l{i}_code','Label':f'l{i}_label','Definition':f'l{i}_definition','Example_Technologies':f'l{i}_technologies'})[[f'l{i}_code',f'l{i}_label',f'l{i}_definition',f'l{i}_technologies']]
				code_level_child = code_level_child.rename(columns={'Code':f'l{i+1}_code','Label':f'l{i+1}_label','Definition':f'l{i+1}_definition','Example_Technologies':f'l{i+1}_technologies'})[[f'l{i+1}_code',f'l{i+1}_label',f'l{i+1}_definition',f'l{i+1}_technologies']]

				code_level_child[f'l{i+1}_parent_code'] = code_level_child[f'l{i+1}_code'].str.rsplit('.',expand=True,n=1)[0]

				
				if df.empty:
					df = code_level_parent.merge(code_level_child,left_on=f'l{i}_code',right_on=f'l{i+1}_parent_code',how='inner')
				else:
					df = df.merge(code_level_child,left_on=f'l{i}_code',right_on=f'l{i+1}_parent_code',how='inner')
		else:
			taxonomy_codes.rename(columns={'Code':'l1_code', 'Label': 'l1_label', 'Definition': 'l1_definition', 'Example_Technologies': 'l1_technologies'},inplace=True)
			df = taxonomy_codes

		# Initialize an empty string for the text column
		text_column = ""

		# Iterate through each level
		for i in range(1, self.taxonomy_levels + 1):
			# Generate the dynamic field names based on the level
			code_field = f'l{i}_code'
			label_field = f'l{i}_label'
			definition_field = f'l{i}_definition'
			technology_field = f'l{i}_technologies'

			# Build the text for the current level
			if i > 1:
				# Add a space and additional formatting as needed for levels beyond the first
				text_column += " "

			# Append category information
			text_column += f"{self.prefix_dct[i]} Category Code & Label: " + "'" + df[code_field] + " - " + df[label_field] + "'. "
			if df[definition_field].notna().all():
				text_column += f"{self.prefix_dct[i]} Category Definition: " + "'" + df[definition_field] + "'"

		# Assign the constructed text column to the dataframe
		df['text'] = text_column

		self.taxonomy_codes = df

	def _init_llm(self):

		'''
		:: Authenticate to azure & define Chat + Embeddings models
		'''

		# Define model / embeddings for taxonomy mapping
		azure_mapping = AzureSetUp(temperature=0)
		azure_mapping._setup()

		# Define chat model
		self.azure_chat = azure_mapping.azure_chat
		# Define embeddings model
		self.azure_embeddings = azure_mapping.azure_embeddings_model

		# Define model for text summarization
		azure_summarize = AzureSetUp(temperature=0.25)
		azure_summarize._setup()
		self.azure_summarize = azure_summarize.azure_chat

	def _vector_database(self):

		''' 
		:: Store taxonomy labels/descriptions in vector db ::

		'''

		# Load documents
		loader = DataFrameLoader(self.taxonomy_codes[['text']])
		documents = loader.load()

		# Define vector db
		self.db = FAISS.from_documents(documents,self.azure_embeddings)

	def _setup_retriever(self):

		''' 
		:: Create retriever tool that returns relevant taxonomy documents from vector db ::

		'''

		retriever = self.db.as_retriever()

		tool = create_retriever_tool(
			retriever,
			f"{self.taxonomy_specific.replace(' ','_')}Tax_Retriever",
			f"The {self.taxonomy_specific} Taxonomy Retriever is a specialized tool designed to streamline the process of categorizing input text into the {self.taxonomy_levels}-level {self.taxonomy_specific} Taxonomy. This tool aids in retrieving relevant documents from a comprehensive document store, which includes detailed information about {self.taxonomy_specific} taxonomy categories and sub-categories." 
		)
		
		self.tools = [tool]

	def _define_agent(self):

		''' 
		:: Create conversational retrieval agent ::

		'''

		self.agent_executor = create_conversational_retrieval_agent(
									self.azure_chat
									,self.tools
									,remember_intermediate_steps=False
									,verbose=True
									,handle_parsing_errors=False
							)

	def _prep_rag(self):

		''' 
		:: Populate vector database and define retreiver + agent executor ::

		'''

		self._reshape_taxonomy_codes()
		self._init_llm()
		self._vector_database()
		self._setup_retriever()
		self._define_agent()

	def _check_agent_output_syntax(self,text):

		''' 
		:: 	Approach to ensure consistent output from agent chain ::

		'''

		# Initialize patterns/matches list
		# We will use pattern list to extract codes later
		self.patterns = []
		matches = []

		for level in self.prefix_dct.values():
			# Distinguish flat vs hierarchical category logic
			if self.taxonomy_levels > 1:
				pattern = rf'{level.title()} L{self.taxonomy_levels} Category Code: "([^"]+)'
			else:
				pattern = rf'{level.title()} Category Code: "([^"]+)'

			# We will use this to extract each code level later
			self.patterns.append(pattern)
			matches.append(re.search(pattern, text))

		if None in matches:
			success=False
		else:
			success=True

		return success

	def _summarize_text(self,text):

		'''
		If needed, summarize text before mapping
		'''

		summarize_human_prompt = open_yaml(Path.joinpath(Path(__file__).resolve().parents[3],'config', 'taxonomy_mapper_rag_prompts.yaml'), 'Summarize-Proposal-Text-Human-Prompt')
		prompt = HumanMessage(content=f"""{summarize_human_prompt}{text}""")

		text = self.azure_summarize([prompt]).content

		return text

	def _categorize_text(self, text):
		''' 
		::  Prompt conversational retrieval agent to map text to given taxonomy ::
		'''

		def execute_agent_with_timeout(prompt, text):
			'''
			:: Sometimes the agent will hang forever without responding to the request. 
			If we go 10 minutes without receiving a response, we time out and try again ::
			'''
			with concurrent.futures.ThreadPoolExecutor() as executor:

				future = executor.submit(self.agent_executor, {"input": prompt + " " + text})
				try:
					result = future.result(timeout=180)  # 3 minute timeout
					return result['output'], text
				except concurrent.futures.TimeoutError:
					logging.info('Agent execution timed out. Retrying...')

					return None, text
				except (APIConnectionError, APITimeoutError, InternalServerError, RateLimitError, UnprocessableEntityError) as e:
					logging.info(f'OpenAI error: {e}. Sleeping for 5 minutes & retrying')
					time.sleep(300)
					return None, text
				except BadRequestError as e:
					logging.info(f'OpenAI BadRequestError: {e}. Skipping malformed request...')
					error_message = str(e)
					
					# Sometimes the agent invokes an invalid tool name, which seems to be a transient error
					if "function_call.name" in error_message:
						return None, text
					else:
						return "skip", text
				except Exception as e:
					# Convert the exception message to a string
					error_message = str(e)
					
					# If this is a parsing error, try summarizing text first and then mapping
					if "handle_parsing_errors" in error_message:
						logging.info(e)
						logging.info('Summarize text before attempting to map again')
						summarized_text = self._summarize_text(text)
						return None, summarized_text
					else:
						logging.info(f'An unexpected error occurred: {e}. Skipping...')
						return "skip", text

		# If proposal has any text, use LLM to assign taxonomy labels
		if len(text) > 1:
			num_tokens, truncated_text = token_check(self.openai_token_limit, text, "cl100k_base", prompt=self.prompt)
			logging.info(f"*******Number of tokens {num_tokens}********")
			if num_tokens > self.openai_token_limit:
				logging.info(f'Token count ({num_tokens}) exceeds limit. Using truncated text in mapping')
				text = truncated_text

			# Initialize success parameters
			retry_num = 0
			success = False

			while not success:
				result, text = execute_agent_with_timeout(self.prompt, text)

				if result:
					if result != 'skip':
						success = self._check_agent_output_syntax(result)

						if not success:
							# Increase retry iteration
							retry_num += 1
							# If we tried 5 times and still fail, move on
							if retry_num > 5:
								success = True
								result = ""
							else:
								time.sleep(5)
								logging.info(f'Agent syntax failure. Retry #{retry_num}.')
					else:
						result = ""
						logging.info(f"Failed to process {text[0:100]}")
						success = True # Exit the loop if the result is "skip"
				else:
					success = False  # Retry in case of other transient errors
					# Increase retry iteration
					retry_num += 1

					if retry_num > 5:
						success = True
						result = ""
					else:
						time.sleep(5)
						logging.info(f'Retry # {retry_num}...')
		else:
			result = ""

		return result

	def _run(self):


		if self.df['text'].notna().any():

			# Create vector database & initialize LLM agent
			self._prep_rag()
			df = self.df

			# Assign primary>quaternary codes to all text
			df['Taxonomy_Categories'] = df['text'].apply(lambda x: self._categorize_text(x))

			# # For each taxonomy label (primary, secondary, tertiary, quat..)
			for i, pattern in enumerate(self.patterns):
				prefix_key = i + 1
				lowest_level_column_name = f"{self.prefix_dct[prefix_key]}_l{self.taxonomy_levels}_code"

				df[lowest_level_column_name] = df['Taxonomy_Categories'].str.extract(fr"({pattern})")[1].str.split('-', expand=True)[0].str.strip()
				
				tmp_taxonomy_codes = self.taxonomy_codes.add_prefix(f"{self.prefix_dct[prefix_key]}_")
				df = df.merge(tmp_taxonomy_codes, on=lowest_level_column_name, how='left')
				column_prefix = f"{self.prefix_dct[prefix_key]}_{self.taxonomy_general}_{self.taxonomy_code}"
				

				# For each taxonomy level (1, 2, 3, etc...)
				for i in range(self.taxonomy_levels, 0, -1):
					child_code_col = f"{column_prefix}_L{i}_Code"
					child_label_col = child_code_col.replace('Code', 'Label')
					parent_code_cols = [f"{column_prefix}_L{j}_Code" for j in range(i - 1, 0, -1)]
					parent_label_cols = [col.replace("Code","Label") for col in parent_code_cols]

					# Find rows where parent/child columns are null (excludes rows where taxonomy was manually entered)
					if len(parent_code_cols) > 0:
						cond = df[parent_code_cols].isnull().all(axis=1)
					else:
						cond = df[child_code_col].isnull()

					df.loc[cond, child_code_col] = df.loc[cond, f"{self.prefix_dct[prefix_key]}_l{i}_code"]
					df.loc[cond, child_label_col] = df.loc[cond, f"{self.prefix_dct[prefix_key]}_l{i}_label"]

					# Identify cases where the taxonomy code is manually entered but the label is not & vice versa (typically occurs in TECHPORT)
					null_label_cond = df.loc[(pd.isnull(df[child_label_col]))&(pd.notnull(df[child_code_col]))]
					null_code_cond = df.loc[(pd.isnull(df[child_code_col]))&(pd.notnull(df[child_label_col]))]

					if not null_code_cond.empty or not null_label_cond.empty:
						# Merge with db version of taxonomy code table to fetch missing codes/labels
						db_taxonomy_codes = pd.read_sql(f'select * from taxonomy_codes where Taxonomy="{self.taxonomy_specific}"',con=self.rds_connection)
						df = df.merge(db_taxonomy_codes[['Code','Label']], left_on=child_code_col, right_on='Code',how='left')

						df.loc[null_label_cond.index, child_label_col] = df.loc[null_label_cond.index, "Label"]
						df.loc[null_code_cond.index, child_code_col] = df.loc[null_code_cond.index, "Code"]
						df.drop(columns={'Code','Label'},inplace=True)

			# Clean up text field
			df['text'] = df['text'].apply(lambda x: re.sub(r'\s+', ' ', x).strip())  
	
			return df

def taxonomy_mapping_pipeline(RdsOps
							 ,df
							 ,text_cols
							 ,mapping_cols):
	

	# Make sure all necessary taxonomy columns are present in dataframe
	df = RdsOps.check_for_table_cols(df,mapping_cols)

	# Create text column 
	df = text_column(df,text_cols)

	# Mapping iteration
	df['iteration'] = os.getenv('MAPPING_ITERATION')

	# Flag manaully entered taxonomy values
	df = df.apply(lambda x: flag_manual_tax(x,RdsOps),axis=1)


	# Define different scenarios for initializing TaxonomyMapper
	scenarios = [
		{"taxonomy_specific": "NASA-Technology-2020", "taxonomy_code": "TX", "taxonomy_levels": 3},
		{"taxonomy_specific": "JPL-Technology-2020", "taxonomy_code": "JX", "taxonomy_levels": 3},
		{"taxonomy_specific": "JPL-Science-2021", "taxonomy_code": "JS", "taxonomy_levels": 2},
		{"taxonomy_specific": "JPL-StrategicTechnology-2019", "taxonomy_code": "ST", "taxonomy_levels": 1}
	]

	taxonomy_mappers = []
	for scenario in scenarios:
		taxonomy_mapper = RAGMapper(rds_connection=RdsOps.rds_connection,
			mapping_cols=mapping_cols,
			df=df,
			text_cols=text_cols,
			taxonomy_specific=scenario["taxonomy_specific"],
			taxonomy_code=scenario["taxonomy_code"],
			taxonomy_levels=scenario["taxonomy_levels"]
		)

		# Assign taxonomy values
		df = taxonomy_mapper._run()

		# Keep relevant subset of columns
		df = df[mapping_cols] 

	# Identify technology keywords
	keyword_df = tech_keywords(df)

	return df, keyword_df





