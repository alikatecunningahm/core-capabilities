import json
from unidecode import unidecode
import re

def combine_text_fields(row, cols):

  ''' 
  ::  Combine all relevant text into one string ::

  :param row: row of pandas Dataframe
  :param cols: list of pandas Series with relevant text
  
  :returns: concatenated text
  '''
  
  text = ''
  for col in cols:
    try:
      text += ' ' + row[col]
    except TypeError:
      continue
  return text


def clean_text_for_json(text):
    '''
    :: Function to clean and format the text for JSON ::
    '''
    #Ensure newlines and tabs are properly escaped
    text = text.replace("\n", "\\n")
    text = text.replace("\t", "\\t")
    
    # Ensure backslashes that are not already escaped are properly escaped
    text = re.sub(r'(?<!\\)\\(?!\\)', r'\\\\', text)
    
    # Ensure quotes that are not already escaped are properly escaped
    text = re.sub(r'(?<!\\)"', r'\\"', text)
    
    # Handle specific problematic characters
    text = text.replace("\b", "\\b")
    text = text.replace("\f", "\\f")
    text = text.replace("\r", "\\r")
    
    # Handle the special case for the backslash separately to avoid misinterpretation
    text = re.sub(r'(?<!\\)\\(?!\\)', r'\\\\', text)
    
    # Wrap the cleaned text in double quotes
    text = f"\"{text}\""

    # Remove accentuated characters
    text = unidecode(text)
    
    # Use json.dumps to handle escaping for JSON
    text = json.dumps(text)

    return text


def text_column(df,text_cols):

  '''
  :param df: pandas Dataframe
  :parm text_cols: list of string columns in pandas DataFrame

  :returns: pandas Dataframe with text column
  '''

  # Combine all text into one field
  df['text'] = df.apply(lambda row: combine_text_fields(row, text_cols),axis=1)

  # Make sure text is properly formated for JSON
  df['text'] = df['text'].apply(lambda x: clean_text_for_json(x))

  return df


