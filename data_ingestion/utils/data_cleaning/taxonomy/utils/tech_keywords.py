from utils.config.open_yaml import open_yaml
from pathlib import Path
import pandas as pd
import re

def match_keywords(x,match_dict):
    
    tech_keywords = []
    for k,v in match_dict.items():
        cleaned_k = k.replace("_"," ")
        cleaned_k = cleaned_k.split("-")[0]
        if "All" in k:
            if all(re.search(rf'\b{match}\b',x)!=None for match in v):
                tech_keywords.append(cleaned_k)
        else:
            if any(re.search(rf'\b{match}\b',x)!=None for match in v):
                tech_keywords.append(cleaned_k)
            
    matches = ', '.join(tech_keywords)

    return matches


def tech_keywords(df,match_dict_path=Path.joinpath(Path(__file__).resolve().parents[4], 'config', 'config.yaml')):

	'''
	Find tech keywords in full text / keywords
	'''

	# Open tech keyword dictionary
	match_dict = open_yaml(match_dict_path,'match_dict') 

	# Create a copy of the input dataframe
	keyword_df = df.copy()

	keyword_df['tech_keywords_in_full_text'] = keyword_df['text'].apply(lambda x: match_keywords(x,match_dict))
	keyword_df = keyword_df.set_index('master_index')['tech_keywords_in_full_text'].str.split(',').apply(pd.Series).stack().reset_index()
	keyword_df[0] = keyword_df[0].str.strip()

	keyword_df.rename(columns={0:'tech_keywords_in_full_text'},inplace=True)
	keyword_df.drop(columns={'level_1'},inplace=True)

	return keyword_df