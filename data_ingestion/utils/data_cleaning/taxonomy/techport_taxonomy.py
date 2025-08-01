
import pandas as pd

class TechportTaxonomy(object):

    def __init__(self, db_connection, df):

        self.db_connection = db_connection
        self.df = df
        self.match_dict = {1: 'primary', 2: 'secondary', 3: 'tertiary', 4: 'quaternary'}
        
    def identify_and_filter_cohesive_structures(self, taxonomy_node_column):
        """
        Identify the highest level of each cohesive taxonomy in taxonomy column
        """

        structures = []  # Initialize a list to store the highest level nodes of each cohesive structure
        used_nodes = set()  # Initialize a set to keep track of nodes that have already been processed

        if isinstance(taxonomy_node_column,list):
            if len(taxonomy_node_column) > 0:
                
                for node in taxonomy_node_column:  # Iterate through each taxonomy node
                    if node['taxonomyNodeId'] not in used_nodes:  # Check if the node has not been processed yet
                        structure = []  # Initialize a list to store the current cohesive structure
                        current_node = node  # Start with the current node
                        
                        while current_node:  # Traverse the structure upwards to its parent nodes
                            structure.append(current_node)  # Add the current node to the structure
                            used_nodes.add(current_node['taxonomyNodeId'])  # Mark the current node as processed
                            parent_id = current_node.get('parentNodeId')  # Get the parent node ID
                            # Find the parent node in the taxonomy nodes
                            current_node = next((n for n in taxonomy_node_column if n['taxonomyNodeId'] == parent_id), None)
                            
                        # Find the highest level node in the current structure
                        highest_level_node = max(structure, key=lambda x: x['level'])
                        structures.append(highest_level_node)  # Add the highest level node to the structures list

        
        return structures  # Return the list of highest level nodes from each cohesive structure

    def _fill_taxonomy_columns(self, taxonomy_node_column):
        """
        Store taxonomy data from list of dictionaries > pandas columns
        """
        if "primary" in taxonomy_node_column:
            start_match_num = 1
        else:
            start_match_num = 2

        # Fill the DataFrame with the taxonomy information
        for i, row in self.df.iterrows():
            # If there is at least one node dictionary in the list, process the data!
            if isinstance(row[taxonomy_node_column], list):
                num_nodes = len(row[taxonomy_node_column])
                match_num = start_match_num
                for j in range(num_nodes):
                    if match_num > len(self.match_dict):
                        break

                    taxonomy = row[taxonomy_node_column][j]
                    level = taxonomy.get('level', None)

                    if level is not None:
                        code = taxonomy.get('code', '')
                        title = taxonomy.get('title', '')
                        definition = taxonomy.get('definition', '')

                        self.df.at[i, f'{self.match_dict[match_num]}_NASA_TX_L{level}_Code'] = code
                        self.df.at[i, f'{self.match_dict[match_num]}_NASA_TX_L{level}_Label'] = title
                        self.df.at[i, f'{self.match_dict[match_num]}_NASA_TX_L{level}_Description'] = definition
                    
                    if "additional" in taxonomy_node_column:
                        match_num += 1

    def _extract_taxonomy_info(self):

        """
        Extract primary > quaternary NASA Taxonomy L1, L2, & L3 Codes + Labels from nested dictionary
        """

        # Extract primary taxonomy information
        self._fill_taxonomy_columns('primaryTaxonomyNodes')

        # Extract additional taxonomy categories (up to 4)
        self.df['additionalTaxonomyMaxNodes'] = self.df['additionalTaxonomyNodes'].apply(self.identify_and_filter_cohesive_structures)
        self._fill_taxonomy_columns('additionalTaxonomyMaxNodes')

    def _get_taxonomy_labels(self):
        
        """
        Lookup taxonomy labels in JCC DB for cases where we have a taxonomy code & no label
        """

        # Read in taxonomy code table
        jcc_df_codes = pd.read_sql('select * from taxonomy_codes', con=self.db_connection)

        # Sometimes only the highest level of the taxonomy is present in the raw data, so we attempt to extract parent levels
        for match in self.match_dict.values():
            # Go in inverse order so we can first extract L2 from L3 and then L1 from L2
            for i in range(2, 0, -1):
                try:
                    higher_level_code_column = self.df[f'{match}_NASA_TX_L{i+1}_Code'].str.rsplit('.', n=1, expand=True)[0]
                    self.df[f'{match}_NASA_TX_L{i}_Code'].fillna(value=higher_level_code_column,inplace=True)
                except:
                    pass

            # Join NASA Technology Codes to Taxonomy Code Table to get Labels
            for i in range(1, 4):
                try:
                    self.df = self.df.merge(jcc_df_codes[['Code', 'Label']], left_on=f'{match}_NASA_TX_L{i}_Code', right_on='Code', how='left')
                    self.df[f'{match}_NASA_TX_L{i}_Label'] = self.df['Label']
                    self.df.drop(columns={'Code', 'Label'}, inplace=True)
                
                except:
                    pass

    def _taxonomy_mapper(self):

        if "primaryTaxonomyNodes" in self.df.columns and self.df['primaryTaxonomyNodes'].notna().any():
            # Extract taxonomy codes & labels
            self._extract_taxonomy_info()

            # Fill null taxonomy labels
            self._get_taxonomy_labels()

        # Nulls are showing up as 'nan' strings
        self.df = self.df.replace('nan', None)

        return self.df