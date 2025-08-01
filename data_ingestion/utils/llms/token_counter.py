import tiktoken
import logging

def token_check(token_limit, string: str, encoding_name: str, prompt=False) -> int:

    '''
    Checks for the number of tokens in a string
    '''

    try:
        # Calculate number of tokens in input text
        encoding = tiktoken.get_encoding(encoding_name)
        string_tokens = encoding.encode(string)
        num_string_tokens = len(string_tokens)

        if prompt:
            # Calculate number of tokens in the prompt 
            prompt_tokens = encoding.encode(prompt)
            num_prompt_tokens = len(prompt_tokens)
            # Subtract prompt tokens from max tokens allowed in input text
            max_tokens = token_limit - (num_prompt_tokens + 50)
            # Include prompt tokens in total token count
            total_tokens = num_string_tokens + num_prompt_tokens
        else:
            total_tokens = num_string_tokens
            max_tokens = token_limit
        
        if total_tokens > token_limit:
            truncated_tokens = string_tokens[:max_tokens]
            truncated_text = encoding.decode(truncated_tokens)
        else:
            truncated_text=None
    except:
        logging.info('Encountered error encoding/truncating text. Skipping.')
        total_tokens=None
        truncated_text=None
    
    return total_tokens, truncated_text