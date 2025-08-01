from utils.database.rds import _RdsOperations
import pandas as pd
import numpy as np

class GetfundedTaxonomy(object):

    def __init__(self
        ,db_connection
        ,df
    ):

        self.db_connection = db_connection
        self.df = df

    def _extract_specific_codes(self,tax_prefix,tax_type,tax_code,tax_levels):

        '''
        # Extract child codes from Parent Taxonomy Codes 

        ::parm:: tax_type: Raw nasa_technology or jpl_technology L1 Code value
        ::parm:: tax_code: Standardized tax_type tax_prefix. "TX" or "TA" for nasa_technology, "JX" for jpl_technology
        ''' 

        for i in range(2,tax_levels+1):

            parent_level_code = f"{tax_prefix}_{tax_type}_{tax_code}_L{i-1}_Code"
            child_level_code = self.df['codes'].str.split(".",expand=True)[i-1].str.strip()
            child_level_column = f"{tax_prefix}_{tax_type}_{tax_code}_L{i}_Code"

            try:
                self.df[f'{child_level_column}'] = self.df[f'{parent_level_code}']+"."+child_level_code
            except:
                self.df[f'{child_level_column}'] = None

    def _join_labels(self,tax_prefix,tax_type,tax_code,tax_levels):

        '''
        # Merge taxonomy codes extracted from raw data with taxonomy lookup table in JCC database to get L2 > L4 taxonomy category labels

        ::parm:: tax_type: nasa_technology or jpl_technology
        ::parm:: tax_code: Standardized tax_type tax_prefix. "TA" for nasa_technology, "TX" for jpl_technology
        ''' 

        taxonomy_mapping = pd.read_sql("SELECT Code,Taxonomy,Label from taxonomy_codes",con=self.db_connection)
        # Join extracted taxonomy codes to labels
        for i in range(1,tax_levels+1):

            taxonomy_prefix = f'{tax_prefix}_{tax_type}_{tax_code}_L{i}'
            code_column = taxonomy_prefix + '_Code'
            label_column = taxonomy_prefix + '_Label'

            self.df = self.df.merge(taxonomy_mapping,left_on=code_column, right_on='Code',how='left')
            self.df.drop(columns={'Code','Taxonomy'},inplace=True)
            self.df.rename(columns={'Label': label_column},inplace=True)
    
    def _clean_existing_taxonomy(self,code_col,tax_prefix,tax_code=''):
        
        '''
        Extract child codes from raw taxonomy values + map to taxonomy label

        :param code_col: raw taxonomy category > pd.Series
        :param tax_prefix: specifies whether this is the primary or secondary category > str
        :tax_code: two letter code associated with taxonomy > str

        '''

        # Replace empty strings with None for future logic
        self.df[code_col] = self.df[code_col].replace('',None)

        # If there are any not-null values in series, proceed
        if self.df[code_col].notna().any():

            # Extract the Taxonomy tax_prefix(es) for this taxonomy type
            self.df['tax_code'] = self.df[code_col].str.extract('([A-Z]{2})')

            # Extract Taxonomy Codes
            self.df['codes'] = self.df[f'{code_col}'].str.findall('(\d\.*X?)')
            self.df['codes'] = self.df['codes'].str.join("")

            # We need nulls not empty strings for below logic
            self.df = self.df.replace('',np.nan)
            
            '''
            To match format in JCC taxonomy_code table:
            Add leading zero to 'codes' if the integer part before the decimal point is less than 10,
            but only if 'tax_code' is NaN and 'codes' is not NaN. 
            NASA taxonomy codes include the leading 0 in the raw data, but the JPL taxonomy codes do not. 
            '''
            self.df['codes'] = self.df.apply(
                # Lambda function to apply the logic
                lambda x: (
                    # Add leading zero if the integer part before the decimal point is less than 10
                    ('0' + x['codes'] if int(x['codes'].split('.')[0]) < 10 else x['codes'])
                    # Apply the logic only if 'tax_code' is NaN and 'codes' is not NaN
                    if pd.isna(x['tax_code']) and pd.notna(x['codes']) else x['codes']
                ), 
                axis=1
            )
            
            # JPL Technology Taxonomy Prefix is not included in raw code data
            self.df['tax_code'] = self.df.apply(lambda x: tax_code if pd.notna(x['codes']) and pd.isna(x['tax_code']) else x['tax_code'], axis=1)
            tax_prefix_list = self.df['tax_code'].dropna().unique()

            # Calculate max number of levels for each taxonomy tax_prefix
            self.df['tax_levels'] = self.df['codes'].str.count('\.') + 1
            max_num_levels_by_tax_type = self.df.groupby('tax_code')['tax_levels'].agg({'max'}).reset_index()
            
            # Define taxonomy type based on column name + taxonomy tax_prefix list
            tax_type = code_col.split("_")[0].upper()

            # For each taxonomy tax_prefix, extract the Level 1 Code Column
            for tax_code in tax_prefix_list:
                # Define Level 1 Code Column name
                l1_code_column = f'{tax_prefix}_{tax_type}_{tax_code}_L1_Code'
                # Construct Code by adding the tax code (TX, JX) to the first part of the code (if not null / the taxonomy codes match)
                self.df[l1_code_column] = self.df.apply(
                    lambda x: tax_code + str(x['codes'].split(".")[0]).strip() 
                        if (x['codes'] and x['tax_code'] == tax_code) 
                        else None, 
                    axis=1
                )

                # Find number of levels for this taxonomy tax_prefix using prior calculation
                tax_levels = int(max_num_levels_by_tax_type.loc[max_num_levels_by_tax_type['tax_code'] == tax_code, 'max'].iloc[0])
                
                # Extract all child codes
                self._extract_specific_codes(tax_prefix,tax_type,tax_code,tax_levels)
                # Map Codes to Taxonomy Labels
                self._join_labels(tax_prefix,tax_type,tax_code,tax_levels)
                 
            self.df.drop(columns={'codes'},inplace=True)

    def _run(self):

        """
        Extract NASA / JPL taxonomy codes + merge with labels in database
        """
        self._clean_existing_taxonomy(code_col='nasa_technology',tax_prefix='primary')
        self._clean_existing_taxonomy(code_col='nasa_secondary_technology',tax_prefix='secondary')
        self._clean_existing_taxonomy(code_col='jpl_technology',tax_prefix='primary',tax_code='JX')
        self._clean_existing_taxonomy(code_col='jpl_secondary_technology',tax_prefix='secondary', tax_code='JX')

        return self.df
