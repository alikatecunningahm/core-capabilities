from utils.data_cleaning.general.update_scan import *
import pandas as pd
import logging

def link_proposal_to_task(jcc_app
                            ,proposal_instance
                            ,proposal_project_no_col
                            ,task_plan_instance
                        ): 


    """
    Link proposals to task plans in CMS Suite

    :param jcc_app: instance of JCC_App class (class)
    :param proposal_instance: proposal dataset (str)
    :param proposal_project_no_col: name of oracle project no. column in proposal dataset
    :param task_plan_instance: task plan dataset (str)

    ::returns:: list of  
    """
        
    def ingest_standardize_data(jcc_app, source_name, source_instance): 
 
        # Ingest full dataset
        logging.info(f'Read in {source_name} data')
        
        source_instance._ingest_data() 
        source_instance._standardize()

        df = source_instance.df.copy()

        return df

    '''
    If we are only processing rows that already exist in the database (update=NO), then we don't need to check for duplicates
    unless for some reason the duplicate table was truncated or deleted
    '''

    # Extract source names from source instances
    proposal_name = proposal_instance.split("_")[0]
    task_plan_name = task_plan_instance.split("_")[0]

    # Check to see if we are updating either parent or child source
    if any(source.lower() in jcc_app.source_list for source in [proposal_name, task_plan_name]):

        if jcc_app.update.lower()=='no':

            logging.info('Proposal/task bridge table already populated for this dataset.')
            recalculate = jcc_app.RdsOps._is_empty(f'proposal_task_bridge')
            
            # If we don't need to recalculate, read in proposal/task links from existing table 
            tasks_with_linked_proposal = pd.read_sql('select task_plan_index, master_index from proposal_task_bridge where master_index <> task_plan_index', con=jcc_app.rds_connection)

        else:
            recalculate = True

        if recalculate:

            # Store instances as variables
            proposal_instance = getattr(jcc_app, proposal_instance)
            task_plan_instance = getattr(jcc_app, task_plan_instance)


            # Ingest/standardize proposal/task data sources
            proposal_df = ingest_standardize_data(jcc_app, proposal_name, proposal_instance)
            task_plan_df = ingest_standardize_data(jcc_app, task_plan_name, task_plan_instance)

            logging.info(f'Scanning for new proposal/task links across {proposal_name}/{task_plan_name}')
            # Extract task plan project no. (if there are no project no's: empty list [])
            task_plan_projects = task_plan_df[['master_index','project']].explode('project')
            task_plan_projects = task_plan_projects.set_index('master_index')['project'].apply(pd.Series).reset_index()
            task_plan_projects.rename(columns={'master_index':'task_plan_index', 'project number': 'oracle_project_number'},inplace=True)

            # Left join tasks to proposals 
            proposal_df[proposal_project_no_col] = proposal_df[proposal_project_no_col].astype('str')
            proposal_task_overlap = task_plan_projects.merge(proposal_df,left_on='oracle_project_number',right_on=proposal_project_no_col,how='left')

            # Identify tasks that have related proposals & vice versa
            tasks_with_linked_proposal = proposal_task_overlap.loc[pd.notnull(proposal_task_overlap['master_index'])]
            
            # For tasks that do NOT have a related proposal - fill null master index with task plan index 
            proposal_task_overlap['master_index'] = proposal_task_overlap['master_index'].fillna(value=proposal_task_overlap['task_plan_index'])

            # Subset relevant columns & store bridge table in database
            jcc_app.RdsOps.update_tables([proposal_task_overlap[['master_index','task_plan_index','oracle_project_number']]], 'Proposal task bridge') 

        return tasks_with_linked_proposal

    else:

        logging.info(f'Skip {proposal_name}/{task_plan_name} linkage calculation - these sources are not included in update list.')
        return pd.DataFrame()


