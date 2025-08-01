from utils.data_cleaning.author_network.utils.name_role_cleaning import AuthorDisambiguation
from utils.data_cleaning.author_network.utils.affiliation_cleaning import CleanAffiliation
from utils.data_cleaning.author_network.utils.extract_org_levels import extract_orgs
import pandas as pd

class CapAuthors(object):

    def __init__(self,df,source):

        self.df = df
        self.source = source

    def _clean_pi_authors(self):
    
        df = self.df.copy()

        # Subset relevant columns
        df = df[['master_index','principal_investigator.display_name', 'principal_investigator.badge_number','PIOrg']]
        # Standardize column names
        df.rename(columns={'principal_investigator.display_name':'original_name','principal_investigator.badge_number': 'badge_number'},inplace=True)
        # Set static categories
        df['role'] = "PI"
        df['raw_affiliation'] = "Jet Propulsion Laboratory"
        # Extract org info
        df = extract_orgs(df,'PIOrg')
        df.drop(columns={'PIOrg'},inplace=True, errors='ignore')

        self.df_pis = df

    def _clean_internal_cois(self):
    
        df = self.df.copy()

        # Drop null rows
        df = df.loc[pd.notnull(df['co_investigators'])]

        if df.shape[0] > 0:
            # Subset relevant columns
            df = df[['master_index','co_investigators']]
            # New line item for each co-investigator
            df = df.set_index('master_index').explode('co_investigators')
            # Expand co-investigator dictionary
            df = df['co_investigators'].apply(pd.Series)
            # Drop nulls
            df = df.loc[pd.notnull(df['display_name'])]
            # Standardize column names
            df.rename(columns={'display_name':'original_name'},inplace=True)
            # Set static categories
            df['role'] = "CO-I"
            df['raw_affiliation'] = "Jet Propulsion Laboratory"
            # Extract org info
            df = extract_orgs(df,'org_number')
            df.drop(columns={0,'first_name','last_name','username','org_number'},inplace=True, errors='ignore')
            df = df.reset_index()
            self.df_internal_cois = df
        else:
            self.df_internal_cois = pd.DataFrame()

    def _clean_external_cois(self):
    
        df = self.df.copy()

        # Drop null rows
        df = df.loc[pd.notnull(df['other_investigators'])]

        if df.shape[0] > 0:
            # Subset relevant columns
            df = df[['master_index','other_investigators']]
            # New line item for each co-investigator
            df = df.set_index('master_index').explode('other_investigators')
            # Expand co-investigator dictionary
            df = df['other_investigators'].apply(pd.Series)
            # Drop nulls
            df = df.loc[pd.notnull(df['name'])]
            # Standardize column names
            df.rename(columns={'name':'original_name','affiliation':'raw_affiliation'},inplace=True)
            # Set static categories
            df['role'] = "CO-I"
            df = df.reset_index()
            self.df_external_cois = df
        else:
            self.df_external_cois = pd.DataFrame()

    def _standardize(self):

        # Concatenate PI / CO-I author information, assign author_index, and standardize data 
        df = pd.concat([self.df_pis,self.df_internal_cois,self.df_external_cois]).reset_index(drop=True)
        # Standardize affiliations
        df = CleanAffiliation(df,'raw_affiliation')._standardize()
        # Instantiate AuthorDisambiguation class
        AuthorName = AuthorDisambiguation(df,self.source)
        # Fuzzy map RTD names to IKG
        df = AuthorName.run_app()

        self.df_all_authors = df

    def _all_author_tables(self):

        self.df_author_table = self.df_all_authors[['master_index','author_index','original_name', 'cleaned_name', 'badge_number', 'role','directorate','division','section','section_group','badge_number','ikg_flag']].drop_duplicates(keep='first')
        # There are some author / master_index duplicates in the raw data
        self.df_author_table = self.df_author_table.sort_values(by=['master_index','author_index','section_group']).drop_duplicates(subset=['master_index','author_index'],keep='last')
        self.df_author_org_table = self.df_all_authors[['author_index','raw_affiliation', 'affiliation']].drop_duplicates(subset=['author_index','affiliation'],keep='first')
        self.df_master_org_table = self.df_all_authors[['master_index','raw_affiliation', 'affiliation']].drop_duplicates(subset=['master_index','affiliation'],keep='first')

    def _run_(self):

        # PI authors
        self._clean_pi_authors()
        # Internal CO-I's
        self._clean_internal_cois()
        # External CO-I's
        self._clean_external_cois()
        # Concat PI & CO-I info & standardize
        self._standardize()
        self._all_author_tables()

        return self.df_author_table, self.df_author_org_table, self.df_master_org_table


