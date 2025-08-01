from utils.data_cleaning.author_network.utils.name_role_cleaning import AuthorDisambiguation
from utils.data_cleaning.author_network.utils.affiliation_cleaning import CleanAffiliation
from utils.data_cleaning.author_network.utils.extract_org_levels import extract_orgs
import pandas as pd

class PdrdfAuthors(object):

    def __init__(self,df,source):

        self.df = df
        self.source = "PDRDF"

    def _clean_pi_authors(self):
    
        df = self.df.copy()

        # Subset relevant columns
        df = df[['master_index','principal_investigator.display_name','principal_investigator.badge_number','PIOrg']]
        # Standardize column names
        df.rename(columns={'principal_investigator.display_name':'original_name'
            ,'principal_investigator.badge_number': 'badge_number'}
        ,inplace=True)
        # Set static categories
        df['role'] = "PI"
        df['raw_affiliation'] = "Jet Propulsion Laboratory"
        # Extract org info
        df = extract_orgs(df,'PIOrg')
        df.drop(columns={'PIOrg'},inplace=True)

        self.df_pis = df

    def _standardize(self):

        df = self.df_pis
        # Standardize affiliations
        df = CleanAffiliation(df,'raw_affiliation')._standardize()
        # Instantiate AuthorDisambiguation class
        AuthorName = AuthorDisambiguation(df,self.source)
        # Fuzzy map PDRDF names to IKG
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
        # Standardize Info
        self._standardize()
        self._all_author_tables()

        return self.df_author_table, self.df_author_org_table, self.df_master_org_table


