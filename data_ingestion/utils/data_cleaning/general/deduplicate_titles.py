from fuzzywuzzy import fuzz, process
from tqdm import tqdm
import pandas as pd
import logging

def standardize_proposal_title(df,in_column_name,out_column_name):

    '''
    Clean proposal title text
    '''

    df[out_column_name]=df[in_column_name].str.strip()
    df[out_column_name]=df[out_column_name].str.upper()
    df[out_column_name]=df[out_column_name].str.replace('/s+',' ')
    df[out_column_name]=df[out_column_name].str.replace('[^a-zA-Z0-9\s]','',regex=True)
    # Techport has an annoying habit of appending phase / year info to title :{
    df[out_column_name]=df[out_column_name].str.replace('\(?(YEAR|PHASE) (\d{1}|\w{1,2})\)?$','',regex=True)

    return df

def fuzzy_map(s1, s2, threshold=90):

    """
    This function identifies and maps closely matching elements between two sequences (s1 and s2) based on a specified similarity threshold.
    It utilizes a fuzzy string matching technique to compare each element from the first sequence (s1) against all elements in the second sequence (s2).
    If the closest match for an element in s1 has a similarity score above the specified threshold (default is 90 out of 100),
    it considers these elements as duplicates.

    Parameters:
    - s1: First sequence of strings to compare.
    - s2: Second sequence of strings to compare against the first.
    - threshold: The minimum similarity score (out of 100) to consider two strings as matches. Default is 95.

    Returns:
    - A list of dictionaries, where each dictionary contains 'base_title' from s1 and its 'match_title' in s2 that surpasses the similarity threshold.
    """

    duplicates = []

    # Initialize tqdm with the total length of s1
    progress = tqdm(s1, desc="Fuzzy mapping proposal titles", ncols=80)
    
    for item in progress:
        # Use process.extractOne to find the closest match above the threshold
        result = process.extractOne(item, s2, score_cutoff=threshold)
        if result:  # Check if a match was found
            duplicate = {}
            duplicate['base_title'] = item
            duplicate['match_title'] = result[0]
            duplicates.append(duplicate)
    
    return duplicates

def flag_duplicate_titles(jcc_app
                            ,source_one_instance
                            ,source_two_instance
                            ,db_columns
                            ,program_filter=None
                        ): 


    """
    Identify records that exist in multiple data sources & log in database

    :param jcc_app: instance of JCC_App class (class)
    :param source_one_instance: child dataset to augment with additional data (str)
    :param source_two_instance: parent dataset to retrieve additonal information from (str)
    :param db_columns: list of columns in source1/source2 duplicate table
    :param program_filter: Filters data source 2 down to relevant records (i.e. when comparing CIF to Techport, we only care about JPL CIF records in Techport)

    ::returns:: None 
    """
        
    def ingest_standardize_data(source_hierarchy, source_name, source_instance): 

        # Ingest/standardize data
        logging.info(f'Read in {source_name} data')
        if hasattr(source_instance, '_ingest_data'):
            source_instance._ingest_data()
        source_instance._standardize()

        # Child records are augmented with parent data 
        if source_hierarchy=='one':
            source_df = source_instance.deduplicate_child
        else:
            source_df = source_instance.deduplicate_parent

        # Rename columns for future merge
        source_df.columns = [f'{source_name}_{col}' for col in source_df.columns]

        return source_df

    # Extract source names from source instances
    source_one_name = source_one_instance.split("_")[0]
    source_two_name = source_two_instance.split("_")[0]

    # Store instances as variables
    source_one_instance = getattr(jcc_app, source_one_instance)
    source_two_instance = getattr(jcc_app, source_two_instance)

    # Check to see if we are updating either parent or child source
    if any(source.lower() in jcc_app.source_list for source in [source_one_name, source_two_name]):

        '''
        If we are only processing rows that already exist in the database (update=NO), then we don't need to check for duplicates
        unless for some reason the duplicate table was truncated or deleted
        '''
        if jcc_app.update.lower()=='no':
            recalculate = jcc_app.RdsOps._is_empty(f'{source_one_name}_{source_two_name}_duplicates')

        else:
            recalculate = True 

        # Initialize cross_source_duplicates dataframe
        cross_source_duplicates = pd.DataFrame()         

        if recalculate:

            logging.info(f'Scanning for {source_one_name}/{source_two_name} duplicates')

            # Ingest/standardize source 1
            source_one_df = ingest_standardize_data('one', source_one_name, source_one_instance)

            # Ingest/standardize source 2
            source_two_df = ingest_standardize_data('two', source_two_name, source_two_instance)

            # Filter source 2 down to shared programs if possible
            if program_filter:
                program_name = program_filter.split(" - ")[0]
                program_type = program_filter.split(" - ")[1]

                logging.info(f'Filtering {source_two_name} on program={program_name}')
                source_two_df = source_two_df.loc[source_two_df[f'{source_two_name}_program_office_{program_type}'].str.contains(program_name)]

            # Identify titles that exist in both sources
            cross_source_duplicates = pd.DataFrame(fuzzy_map(source_one_df[f'{source_one_name}_cleaned_title'].unique(),source_two_df[f'{source_two_name}_cleaned_title'].unique()))
            
            # If we detected any duplicates, store in database
            if cross_source_duplicates.shape[0]:
                # Merge with source dataframes to get start years
                cross_source_duplicates = cross_source_duplicates.merge(source_one_df,left_on='base_title',right_on=f'{source_one_name}_cleaned_title',how='inner')        
                # Full list of proposals the exist in both sources
                all_duplicates = cross_source_duplicates.merge(source_two_df,left_on=['match_title'],right_on=[f'{source_two_name}_cleaned_title'],how='inner')

                dupes_table = all_duplicates[db_columns]
                jcc_app.RdsOps.update_tables([dupes_table], source_one_name) 

            else:
                logging.info(f'No duplicates detected across {source_one_name}/{source_two_name} datasets')

        else: 

            logging.info(f'{source_one_name}/{source_two_name} duplicate table already populated for this dataset')

    else:

        logging.info(f'Skip {source_one_name}/{source_two_name} duplicate check - these sources are not included in update list.')

def blend_data(origin_source_row,blend_columns,blend_source,blend_id_column):

    """
    This function enhances a row from an original data source by blending in data from a secondary source based on shared columns.
    For each shared column, if the original source row has a null value and the corresponding value in the secondary source is not null,
    the function updates the original source row with the value from the secondary source. Additionally, it marks the row to indicate
    that blending has occurred by setting the 'blended_source' to the name of the secondary source and 'blended_record' to the value
    from a specified identifier column of the secondary source.

    Parameters:
    - origin_source_row (pd.Series or dict): A row from the original data source represented as a Pandas Series or dictionary.
    - shared_columns (list): A list of column names that are present in both the original and secondary data sources.
    - blend_source (str): A string identifier for the secondary source from which data is being blended.
    - blend_id_column (str): The name of the column in the secondary source that serves as a unique identifier for the record.

    Returns:
    - The modified original source row with blended data where applicable. The row is also annotated with the source of the blended data
      and the identifier of the blended record if a blend occurs.
    """
        
    for column in blend_columns:
            source_column = column
            blend_column = blend_source + "_" + column

            if pd.isnull(origin_source_row[source_column]) and pd.notnull(origin_source_row[blend_column]):
                origin_source_row['blended_source'] = blend_source.upper()
                origin_source_row['blended_record_id'] = origin_source_row[blend_id_column]
                origin_source_row[source_column] = origin_source_row[blend_column]
                
    return origin_source_row

def group_similar_titles(RdsOps, rds_connection, similarity_threshold=90):
    
    # Read in full master table (except web/cms because these are formatted differently)
    master = pd.read_sql('select * from `master` where master_index not like "WEB%%" and master_index not like "CMS%%"',con=rds_connection)
    master.drop(columns={'proposal_id'},inplace=True)

    # Clean titles / Define list of unique titles in master table
    master = standardize_proposal_title(master,'title','cleaned_title')
    titles = master['cleaned_title'].unique().tolist()

    # Initialize a list to hold the group ID for each title
    group_ids = [None] * len(titles)
    
    # Start with group ID 1
    current_group_id = 1

    # Initialize tqdm with the total length of s1
    progress = tqdm(enumerate(titles), total=len(titles), desc="Grouping similar proposal titles", ncols=80)
        
    for i, title_i in progress:

        if group_ids[i] is not None:
            # If this title has already been assigned a group, skip it
            continue
        
        # Assign the current group ID to this title
        group_ids[i] = current_group_id
        
        for j in range(i + 1, len(titles)):
            if group_ids[j] is not None:
                # If this title has already been assigned a group, skip it
                continue
            
            # Calculate similarity using FuzzyWuzzy
            similarity = fuzz.ratio(title_i.lower(), titles[j].lower())
            
            # Group titles if the similarity is above the threshold
            if similarity >= similarity_threshold:
                group_ids[j] = current_group_id
        
        # Move to the next group ID for the next iteration
        current_group_id += 1
    
    # Generate the output format
    grouped_titles = []
    for title, group_id in zip(titles, group_ids):
        grouped_titles.append({"cleaned_title": title, "proposal_id": group_id})

    grouped_titles_df = pd.DataFrame(grouped_titles)

    # Merge groups back with master and update table with proposal_id
    master = master.merge(grouped_titles_df,on='cleaned_title',how='left')
    master.drop(columns={'cleaned_title'},inplace=True)
    RdsOps.update_tables([master])

