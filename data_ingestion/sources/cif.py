# imports #
from app import JCC_App
from utils.data_cleaning.general.sponsor_standardization import standardize_sponsors
from utils.data_cleaning.general.create_master_index import *
from utils.data_cleaning.general.deduplicate_titles import *
from utils.data_cleaning.general.update_scan import *
from utils.data_cleaning.taxonomy.rag_mapper import taxonomy_mapping_pipeline
from utils.data_cleaning.author_network.cif_author_network import CifAuthors
from datetime import datetime
from pathlib import Path
import pandas as pd
import logging

class UpdateCif:

    def __init__(self
        ,jcc_app
        ,source
        ,cif_path=Path.joinpath(Path(__file__).resolve().parents[2],'documents','cif_raw.xlsx')
    ):

        self.jcc_app = jcc_app
        self.source = source
        self.df = pd.read_excel(cif_path, header=1)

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

    def _standardize(self):

        df = self.df

        # Clean proposal title before index creation
        df = standardize_proposal_title(df,'Title','cleaned_title')
        
        # Create unique identifier for each proposal
        df['source'] = self.source
        df = master_index(self.source,df,['cleaned_title','FY'])

        # Preserve raw API data in lookup
        self.lookup = self._lookup_table(df)

        # Standardize column names
        df.rename(columns={
                            'FY': 'start_year'
                            ,'Title': 'title'
                            ,'$k': 'yearly_funding'
                        }
        ,inplace=True)


        # Store possible cif/techport dupes before update scan - for use in deduplicate_titles logic
        self.deduplicate_child = df.copy()
        
        # Set update mode
        df = self._update_scan(df)

        # Adhere to database column name rules 
        df = self.jcc_app.RdsOps.standardize_columns(df)

        self.df = df

    def _handle_duplicates(self):

        '''
        Augment CIF records with Techport fields (trl info, project description/benefits) when possible
        '''
        # I think we will remove this after adding duplicate data to static workbook
        cif = self.df

        # Define original list of columns in CIF dataframe
        original_cif_columns = cif.columns.tolist()

        # Read in CIF/Techport duplicate table
        cif_techport_dupes = pd.read_sql('select * from cif_techport_duplicates',con=self.jcc_app.rds_connection)
        # Filter down to exact title / year matches
        cif_techport_dupes = cif_techport_dupes.loc[cif_techport_dupes['cif_start_year']==cif_techport_dupes['techport_start_year']]

        # Merge back with original CIF data
        cif = cif.merge(cif_techport_dupes[['cif_master_index','techport_projectId','techport_trl_start','techport_trl_end','techport_description','techport_benefits']],left_on='master_index',right_on='cif_master_index',how='left')

        # Remove "techport" id from column names
        cif.columns = [col.split("_", maxsplit=1)[1] if "techport" in col else col for col in cif.columns]            

        # Define list of cols we got from techport
        new_columns = ['trl_start','trl_end','description','benefits','blended_record_id','blended_source']
        new_column_list = original_cif_columns + new_columns

        # If any of the new columns have values, we know this is a blended record
        cif['blended_record_id'] = cif.apply(lambda x: x['projectId'] if pd.notnull(x[new_columns[0]]) else None, axis=1)
        cif['blended_source'] = cif.apply(lambda x: 'TECHPORT' if pd.notnull(x['blended_record_id']) else None, axis=1)

        # Subset relevant columns
        self.df = cif[new_column_list]
        
    def _master_table(self):

        master = self.df.copy()

        # Align master and lookup table indices
        self.lookup = self.lookup.loc[self.lookup['master_index'].isin(master['master_index'].unique())]

        # Standardize program
        master['program_office_general'] = self.source
        master['program_office_specific'] = f'Center Innovation Fund: JPL {self.source}'
        
        # Standardize sponsors
        master['sponsor_category_general'] = 'DIRECT'
        master['sponsor_category_specific'] = 'nasa'
        master = master.apply(lambda x: standardize_sponsors(x,program_office='program_office_general',sponsor_type='sponsor_category_specific'),axis=1)

        # Set static values
        master['is_proposal'] = 1
        master['tech_flag'] = 1
        # Last updated start_year
        master['last_updated'] = datetime.now()
        
        # Initialize missing columns to None
        master = self.jcc_app.RdsOps.check_for_table_cols(master,self.jcc_app.master_cols)

        # Subset to master columns
        self.master = master[self.jcc_app.master_cols]

    def _mapping_table(self):

        """
        Maps JPL Strategic Technology, NASA Technology, JPL Technology, & JPL Science Taxonomies
        """

        taxonomy = self.df.copy()

        text_cols = ['title','description','benefits']

        # If running on a subset of data, it is possible that not all of these columns are in the dataframe
        text_cols = [col for col in text_cols if col in taxonomy.columns]
        
        taxonomy, self.tech_keywords = taxonomy_mapping_pipeline(self.jcc_app.RdsOps
                                                                    ,taxonomy
                                                                    ,text_cols
                                                                    ,self.jcc_app.mapping_cols
                                                                )
        
        # Store text in separate table
        self.document_text = taxonomy[['master_index','text']]
        self.taxonomy = taxonomy.drop(columns={'text','abstract','objective','relevance','approach','significance'})

    def _author_tables(self):

        authors = self.df.copy()

        Authors = CifAuthors(authors,self.source)
        self.author_table, self.author_org_table, self.master_org_table = Authors._run_()

    def _participating_orgs(self):
        
        self.participating_orgs = self.author_table[['master_index','directorate','division','section','section_group']].drop_duplicates(keep='first')
        
    def _yearly_funding(self):

        yearly_funding = self.df.copy()
        
        yearly_funding.rename(columns={'start_year': 'year'},inplace=True)
        
        yearly_funding['yearly_funding'] = yearly_funding['yearly_funding'].astype('float64') * 1000
        yearly_funding['yearly_fte'] = yearly_funding['yearly_funding']/250000
        
        self.yearly_funding = yearly_funding[['master_index','year','yearly_funding','yearly_fte']]

    def _update(self):

        self.jcc_app.RdsOps.update_tables(
            [self.lookup
            ,self.master
            ,self.taxonomy
            ,self.document_text
            ,self.tech_keywords
            ,self.author_table
            ,self.author_org_table
            ,self.master_org_table
            ,self.participating_orgs
            ,self.yearly_funding]
            ,self.source
        )

    def _run_(self):

        logging.info(f'Reading in {self.source} Excel File')
        logging.info(f'Standardize {self.source} data')
        self._standardize()
        self._handle_duplicates()
        self._master_table()
        self._mapping_table()
        self._author_tables()
        self._participating_orgs()
        self._yearly_funding()
        self._update()

