# imports #
from app import JCC_App
from utils.llms.azure import AzureSetUp
from utils.data_cleaning.general.create_master_index import *
from utils.data_cleaning.general.update_scan import *
from utils.data_cleaning.taxonomy.utils.map_reduce_refine import map_reduce_refine_chain
from utils.data_cleaning.taxonomy.rag_mapper import taxonomy_mapping_pipeline
from utils.data_cleaning.author_network.utils.extract_org_levels import extract_orgs
from langchain.schema import SystemMessage, HumanMessage
from utils.llms.token_counter import token_check
from utils.config.open_yaml import open_yaml
from datetime import datetime
from pathlib import Path
from tika import parser
from tqdm import tqdm
import pandas as pd
import numpy as np
import requests
import logging
import json
import re
import os

class UpdateCms:

    def __init__(self
        ,jcc_app
        ,source
    ):
        
        self.jcc_app = jcc_app
        self.source = source
        self.prime_contracts = ['80NM0018D0004']
        self.deliverable_attachment_endpoint="https://soasw-int.jpl.nasa.gov/ebis/cms/deliverableAttachment?attachmentID="
        self.task_plan_attachment_endpoint="https://soasw-int.jpl.nasa.gov/ebis/cms/taskPlanAttachment"
        self.openai_token_limit = int(os.getenv('OPENAI_TOKEN_LIMIT'))
        self.prompt_path = Path.joinpath(Path(__file__).resolve().parents[1],'config','taxonomy_mapper_rag_prompts.yaml')

    def _ingest_data(self):

        dfs = []

        for prime_contract in self.prime_contracts:
            if prime_contract == '80NM0018D0004':
                valid_years = list(range(2018, datetime.now().year + 1))
            elif prime_contract == 'NNN12AA01C':
                valid_years = list(range(2012, 2019))
            elif prime_contract == 'NAS7-03001':
                valid_years = list(range(2003,2013))
            else:
                logging.error("Error: You must provide a prime contract from this list: '80NM0018D0004', 'NNN12AA01C', 'NAS7-03001'.")
                sys.exit(1)  # Exits the script with a status code of 1 indicating an error.
            for year in valid_years:
                endpoint = f"https://soasw-int.jpl.nasa.gov/ebis/cms/deliverableInfo?Contract={prime_contract}&Year={year}"
                r = requests.get(endpoint,verify=False)
                data = r.json()['task orders']
                df = pd.json_normalize(data)
                dfs.append(df)

        self.df = pd.concat(dfs, ignore_index=True)

    def _init_llm(self):

        '''
        :: Authenticate to azure & define Chat model
        '''

        # Initialize azure chat model
        azure = AzureSetUp(temperature=0.25)
        azure._setup()

        self.azure_chat = azure.azure_chat 

    @staticmethod
    def dynamic_correct_year(date_str):

        # Get the first two digits of the current year
        current_year_first_two_digits = datetime.now().year // 100

        # Handle malformed dates (yrs that start with i.e. 0019)
        if pd.isna(date_str):
            return None
        # Replace the first two digits of the year with the first two digits of the current year
        corrected_date_str = re.sub(r'^\d{2}', str(current_year_first_two_digits), date_str)
        return corrected_date_str

    @staticmethod
    def datetime_format(x):
        """
        Function to convert a pandas series containing date strings into a '%y-%m-%d' format.
        It handles dates in the '%Y-%m-%dT%H:%M:%SZ' format and coerces errors.
        
        Args:
        series (pd.Series): A pandas series containing date strings.

        Returns:
        pd.Series: A pandas series with dates formatted as '%y-%m-%d'.
        """
        return pd.to_datetime(x, errors='coerce', format='%Y-%m-%dT%H:%M:%SZ').dt.strftime('%y-%m-%d')

    def _lookup_table(self,df):

        '''
        Store raw data in lookup table
        '''

        # Do not include columns that are in master table / doc text table (w/ exception of PK)
        lookup_exclusions = self.jcc_app.master_cols + ['uuid_text']
        lookup_exclusions.remove('master_index')

        lookup_columns = [col for col in df.columns if col not in lookup_exclusions]
            
        lookup = df[lookup_columns].astype('str')

        return lookup

    def _update_scan(self,df):

        '''
        Apply logic for update settings
        '''

        df = scan_new_rows(jcc_app=self.jcc_app
            ,source=self.source
            ,df=df
            ,con=self.jcc_app.rds_connection)

        return df

    def _master_index(self,df):

        '''
        # Create unique identifier for each task
        '''

        # Create unique identifier for each task
        df['source'] = self.source
        df = master_index(self.source,df,['task order'])

        return df

    @staticmethod
    def filters(df):

        '''
        Apply necessary filters
        '''

        df = df.loc[df['sponsor_category_general']!='C']

        return df

    def _standardize(self):

        df = self.df

        # Calculate master index
        df = self._master_index(df)

        # Standardize column anmes
        df = self.jcc_app.RdsOps.standardize_columns(df)

        # Preserve raw API data in lookup
        self.lookup = self._lookup_table(df)

        df.rename(
                columns={
                        'task_order_type':'sponsor_category_general'
                        ,'task_order_title': 'title'
                }
                ,inplace=True


        )

        # Filter out construction related tasks
        df = self.filters(df)

        # Set update mode
        df = self._update_scan(df)

        self.df = df

    def _master_table(self):

        master = self.df.copy()

        # Align master and lookup table indices
        self.lookup = self.lookup.loc[self.lookup['master_index'].isin(master['master_index'].unique())]
        
        # Standardize sponsors
        master['sponsor_category_general'] = master['sponsor_category_general'].str.strip()
        master['sponsor_category_general'] = master['sponsor_category_general'].str.upper()
        master['sponsor_category_specific'] = master['sponsor_category_general'].apply(lambda x: "nasa" if x == 'DIRECT' else "non_nasa")

        # Set static values
        master[['is_task_plan','has_task_plan']] = 1
        master['tech_flag'] = 1
        # Last updated start_year
        master['last_updated'] = datetime.now()

        # Initialize missing columns to None
        master = self.jcc_app.RdsOps.check_for_table_cols(master,self.jcc_app.master_cols)

        # Subset to master columns
        self.master = master[self.jcc_app.master_cols]

    def _deliverables(self):

        '''
        Each task has one or more deliverables. 
        Create table with one row per task/deliverable
        '''

        df_deliverables = self.df.copy()

        # Filter out null deliverables
        df_deliverables['deliverable'] = df_deliverables['deliverable'].apply(lambda x: np.nan if not x else x)
        df_deliverables = df_deliverables.loc[pd.notnull(df_deliverables['deliverable'])]
        # One line per deliverable dictionary
        df_deliverables = df_deliverables[['master_index','deliverable']].explode('deliverable')
        # One column per key in deliverable dictionary
        df_deliverables = df_deliverables.set_index('master_index')['deliverable'].apply(pd.Series)
        
        # Best practice for column names
        df_deliverables = self.jcc_app.RdsOps.standardize_columns(df_deliverables)

        # Fix errors in the 'delivered_date' column
        df_deliverables['delivered_date'] = df_deliverables['delivered_date'].apply(self.dynamic_correct_year)
        # # Standardize format of datetime columns
        df_deliverables['delivered_date'] = self.datetime_format(df_deliverables['delivered_date'])
        df_deliverables['due_date'] = self.datetime_format(df_deliverables['due_date'])
        
        # Filter out deliverables with null delivery date
        df_deliverables = df_deliverables.loc[pd.notnull(df_deliverables['delivered_date'])]
        df_deliverables = df_deliverables.reset_index()
        
        # While df_deliverables still contains attachment/rp columns
        self.deliverable_attachments = df_deliverables.copy()
        self.responsible_persons = df_deliverables.copy() 

        # Drop redundant information & standardize column format
        df_deliverables.drop(columns={'responsible_person','attachment'},inplace=True)
        df_deliverables = self.jcc_app.RdsOps.standardize_columns(df_deliverables)

        self.df_deliverables = df_deliverables

    def _deliverable_attachments(self):

        '''
        Each deliverable has one or more attachments. 
        Create table with one row per deliverable/attachment
        '''

        deliverable_attachments = self.deliverable_attachments

        # Filter out null attachment lists
        deliverable_attachments['attachment'] = deliverable_attachments['attachment'].apply(lambda x: np.nan if not x else x)
        deliverable_attachments = deliverable_attachments.loc[pd.notnull(deliverable_attachments['attachment'])]
        # One row per attachment dictionary
        deliverable_attachments = deliverable_attachments[['master_index', 'deliverable_id', 'attachment']].explode('attachment')
        # One column per key in attachment dictionary
        deliverable_attachments = deliverable_attachments.set_index(['master_index','deliverable_id'])['attachment'].apply(pd.Series).reset_index()
        # Create link to attachment
        deliverable_attachments['attachment_link'] = self.deliverable_attachment_endpoint + deliverable_attachments['attachment id'].astype('str')
        # Standardize column names
        deliverable_attachments = self.jcc_app.RdsOps.standardize_columns(deliverable_attachments)

        self.deliverable_attachments = deliverable_attachments

    def _deliverable_responsible_persons(self):

        '''
        Each deliverable has one or more responsible person. 
        Create table with one row per primary,secondary and tertiary person
        '''

        deliverable_rps = self.responsible_persons

        # One line item per deliverable
        deliverable_rps = deliverable_rps[['master_index','deliverable_id','responsible_person']].explode('responsible_person')
        # Expand responsible persons dictionary to columns
        deliverable_rps = deliverable_rps.set_index(['master_index','deliverable_id'])['responsible_person'].apply(pd.Series).reset_index()
        # Fix column names for database
        deliverable_rps.columns = [col.replace(" ",'_') for col in deliverable_rps.columns] 

        self.deliverable_rps = deliverable_rps

    @staticmethod
    def select_first_revision(revision_list):

        '''
        Selects the first task plan revision from the list.
        'basic' is prioritized; otherwise, the smallest letter is selected.
        '''

        if 'basic' in revision_list:
            return 'basic'
        else:
            # Sort the list and return the first element
            return sorted(revision_list)[0]

    def _task_plan_revision_attachment_ids(self):

        '''
        Most task plans contain multiple revisions.
        This function returns a list of attachment IDs that are associated with the 'earliest' task plan available (basic, a, ...)
        '''

        task_plan_revisions = self.df.copy()

        # One row per revision
        task_plan_revisions = task_plan_revisions.set_index('master_index').explode('task_plan_revision')
        # One column per key in revision dictionary
        task_plan_revisions = task_plan_revisions['task_plan_revision'].apply(pd.Series).reset_index()
        # Standardize column names
        task_plan_revisions = self.jcc_app.RdsOps.standardize_columns(task_plan_revisions)

        # Clean revision field
        task_plan_revisions['task_plan_revision'] = task_plan_revisions['task_plan_revision'].str.strip().str.lower()
        
        # Focus on task plans with revisions
        mask = task_plan_revisions['task_plan_revision'].notnull()
        task_plan_revisions = task_plan_revisions[mask]
        
        # Get a list of all task plan revision per task order group
        task_plan_revisions['task_plan_revision_list'] = task_plan_revisions.groupby('master_index')['task_plan_revision'].transform(lambda x: ', '.join(x))
        task_plan_revisions['task_plan_revision_list'] = task_plan_revisions['task_plan_revision_list'].apply(lambda x: [el for el in x.split(',')])
        task_plan_revisions['first_task_plan_revision'] = task_plan_revisions['task_plan_revision_list'].apply(self.select_first_revision)

        task_plan_revisions['task_plan_date'] = self.datetime_format(task_plan_revisions['task_plan_date'])
        task_plan_revisions['start_date'] = self.datetime_format(task_plan_revisions['start_date'])
        task_plan_revisions['end_date'] = self.datetime_format(task_plan_revisions['end_date'])
        task_plan_revisions = task_plan_revisions.sort_values(by='task_plan_date').drop_duplicates(subset=['master_index','task_plan_revision'],keep='first')

        # Store full list of task plan revisions 
        task_plans = task_plan_revisions.merge(self.df[['master_index','task_plan_title','task_plan_number']],on='master_index',how='inner')
        # Subset relevant columns
        self.task_plans = task_plans[['master_index','task_plan_revision','task_plan_date','estimated_cost','start_date','end_date','description']]

        # Only keep first revision per task plan
        first_revision = task_plan_revisions.loc[(task_plan_revisions['task_plan_revision']==task_plan_revisions['first_task_plan_revision'])]
        # One row per attachment
        first_revision = first_revision.set_index('master_index').explode('task_plan_attachment').reset_index()
        # One column per key in attachment dictionary
        first_revision = first_revision.set_index('master_index')['task_plan_attachment'].apply(pd.Series).reset_index()

        # Exclude excel cost documents
        first_revision['file name'] = first_revision['file name'].fillna(value='')
        first_revision = first_revision.loc[~first_revision['file name'].str.contains('xls')]

        # Attempt to wittle attachments down to true task plan documents
        first_revision['description'] = first_revision['description'].fillna(value='none')
        first_revision = first_revision.loc[first_revision['description'].str.contains('task|basic|none',regex=True,case=False)]

        # Standardize column names
        first_revision = self.jcc_app.RdsOps.standardize_columns(first_revision)

        self.first_revision = first_revision
        self.attachment_ids = first_revision['attachment_id'].dropna().unique()

    def _extract_task_plan_revision_attachment_text(self):

        '''
        Iterate through task plan revision attachment ids and extract text via tika
        '''

        documents = {}

        for i,attachment_id in enumerate(tqdm(self.attachment_ids)):
            link = f'{self.task_plan_attachment_endpoint}?attachmentID={attachment_id}'
            try:
                logging.info(f'Parsing text for task plan attachment id {attachment_id}.')
                parsed_doc = parser.from_file(link, requestOptions={'headers': {"X-Tika-OCRLanguage": "eng+nor", "X-Tika-PDFocrStrategy": "OCR_ONLY"}, 'timeout': 600})
                content = parsed_doc['content']

                if content:
                    documents[attachment_id] = {}
                    documents[attachment_id]['text'] = content
                    documents[attachment_id]['link'] = link

            except:
                raise
                logging.info('Error parsing text. Skipping')

        # Store extracted text in pandas df
        self.task_plan_revision_attachment_text = pd.DataFrame.from_dict(documents,orient='index').reset_index().rename(columns={'index': 'attachment_id'})

    def _summarize_task_plan_attachment_text(self,x):

        self.openai_token_limit = int(os.getenv('OPENAI_TOKEN_LIMIT')) 

        '''
        Summarize basic task plan technical approach using LLM agent
        '''

        logging.info(f'Summarizing task plan document for attachment id {x["attachment_id"]}.')
        text = x['text']

        # Define all prompts
        summarize_sys_prompt = open_yaml(self.prompt_path,'Summarize-Technical-Document-System-Prompt')
        summarize_human_prompt = open_yaml(self.prompt_path,'Summarize-Technical-Document-Human-Prompt')
        map_reduce_refine_prompt = open_yaml(self.prompt_path,'Large-Document-Summary-System-Prompt')

        # Calculate number of tokens in text + prompt and create truncated version of text for later use
        num_tokens, truncated_text = token_check(self.openai_token_limit
                                                ,text
                                                ,"cl100k_base"
                                                ,prompt=summarize_sys_prompt+summarize_human_prompt
                                            )

        # If the text contains any tokens, enter summary loop
        if num_tokens:
            if num_tokens > self.openai_token_limit:
                
                logging.info(f'Original document exceeds token limit ({num_tokens} tokens). Summarize before proceeding.')
                text = map_reduce_refine_chain(self.azure_chat
                                                ,self.openai_token_limit
                                                ,map_reduce_refine_prompt
                                                ,text
                                                ,truncated_text
                                            )

                # Check number of tokens again
                num_tokens, truncated_text = token_check(self.openai_token_limit
                                        ,text
                                        ,"cl100k_base"
                                        ,prompt=summarize_sys_prompt+summarize_human_prompt
                                    )


            try:
                logging.info(f'Summarize goals/technical approach of document ({num_tokens} tokens).')
                
                if num_tokens > self.openai_token_limit:    
                    logging.info(f'Number of tokens still exceeds limit. Use truncated text instead.')
                    text = truncated_text

                sys_message = SystemMessage(content=summarize_sys_prompt)
                prompt = HumanMessage(content=f"""{summarize_human_prompt}{text}""")
                # summary_content = self.azure_chat([sys_message,prompt]).content
                x['technical_summary'] = self.azure_chat([sys_message,prompt]).content

            except:
                logging.info(f'Encountered error summarizing technical approach of document. Use truncated text instead.')
                x['technical_summary'] = truncated_text
        else:
            logging.info(f'No tokens found. Setting technical summary to an empty string.')
            x['technical_summary'] = None

        return x

    def _prep_text_for_mapping(self):

        '''
        (i) Extract relevant info from task plan revision attachment text using _summarize_task_plan_attachment_text method 
        (ii) Ensure that there is only one text value per task order (master_index)
        '''
        # Extract relevant summary from text
        mapping_text = self.task_plan_revision_attachment_text.apply(lambda x: self._summarize_task_plan_attachment_text(x),axis=1)
        
        ''' Sometimes there are more than one attachments per task plan (i.e. a cover letter and the plan itself)
        Avoid duplicates by keeping the attachment with the longest text '''
        mapping_text = mapping_text.merge(self.first_revision,on='attachment_id',how='left')
        mapping_text = mapping_text.loc[mapping_text.groupby('master_index')['text'].apply(lambda x: x.str.len().idxmax() if not x.dropna().empty else None)]

        # Filter out rows with no tokens / no technical summary
        mapping_text = mapping_text.loc[pd.notnull(mapping_text['technical_summary'])]
        mapping_text = mapping_text.loc[~mapping_text['technical_summary'].str.lower().str.contains(r'code 0',regex=True)]

        # Standardize column names
        mapping_text = self.jcc_app.RdsOps.standardize_columns(mapping_text)

        # Double check that there are no master_index duplicates
        try:
            assert not mapping_text.duplicated().any(), "Duplicate values found in the Dataframe"
        except:
            mapping_text.to_csv('mapping_text_with_duplicates',index=False)
            mapping_text.drop_duplicates(subset=['master_index'],keep='first',inplace=True)

        self.taxonomy = mapping_text
        self.task_plan_attachment_links = mapping_text[['master_index','attachment_id','link','file_name']]

    def _mapping_table(self):

        """
        Maps JPL Strategic Technology, NASA Technology, JPL Technology, & JPL Science Taxonomies
        """

        # Prepare task plan revision attachment text for mapping
        self._init_llm()
        self._prep_text_for_mapping()
        
        taxonomy = self.taxonomy.copy()
        text_cols = ['technical_summary']

        taxonomy, self.tech_keywords = taxonomy_mapping_pipeline(self.jcc_app.RdsOps
                                                                    ,taxonomy
                                                                    ,text_cols
                                                                    ,self.jcc_app.mapping_cols
                                                                )

        # One last duplicate check
        taxonomy = taxonomy.drop_duplicates(subset=['master_index'],keep='first')

        # Store text in separate table
        self.document_text = taxonomy[['master_index','text']]
        self.taxonomy = taxonomy.drop(columns={'text','abstract','objective','relevance','approach','significance'})        

    def _participating_orgs(self):

        participating_orgs = self.df.copy()

        # Extract directorate, division, section, group from program office
        participating_orgs = extract_orgs(participating_orgs,'program_office')
        # Subset relevant columns
        self.participating_orgs = participating_orgs[['master_index','directorate','division','section','section_group']].drop_duplicates(keep='first')

    def _update(self):

        self.jcc_app.RdsOps.update_tables(
            [self.lookup
            ,self.master
            ,self.df_deliverables
            ,self.deliverable_attachments
            ,self.deliverable_rps
            ,self.task_plans
            ,self.task_plan_attachment_links
            ,self.taxonomy
            ,self.document_text
            ,self.participating_orgs]
            ,self.source
        )

    def _run_(self):

        logging.info(f'Ingesting task data from {self.source} Suite')
        self._ingest_data()
        logging.info(f'Standardize {self.source} data')
        self._standardize()
        self._master_table()
        self._deliverables()
        self._deliverable_attachments()
        self._deliverable_responsible_persons()
        self._task_plan_revision_attachment_ids()
        self._extract_task_plan_revision_attachment_text()
        self._mapping_table()
        self._participating_orgs()
        self._update()
