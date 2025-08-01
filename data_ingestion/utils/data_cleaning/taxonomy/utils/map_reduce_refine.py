from langchain.chains.summarize import load_summarize_chain
from langchain.text_splitter import TokenTextSplitter
from langchain.docstore.document import Document
from langchain import PromptTemplate
import logging

def map_reduce_refine_chain(model,token_limit,query,text,truncated_text):

    '''
    If a document exceeds the model's max token limit, summarize it first via map-reduce-refine technique 
    '''

    job_doc = [Document(page_content=text)]
    text_splitter = TokenTextSplitter(chunk_size=1000, chunk_overlap=50)
    job_doc = text_splitter.split_documents(job_doc)

    prompt_template = (
        "{question}"
        "\n"
        "\n"
        "{text}"
        "\n"
        "\n"
        "CONCISE SUMMARY:"
    )

    refine_prompt_template = (
        "We have provided an existing summary up to a certain point: {existing_answer}"
        "We have the opportunity to refine the existing summary (only if needed) with some more context below."
        "------------"
        "{text}"
        "------------"
        "Given the new context, and the original summary, please answer {question}."
    )

    question_prompt = PromptTemplate.from_template(prompt_template)
    refine_prompt = PromptTemplate.from_template(refine_prompt_template)

    chain = load_summarize_chain(
        model,
        chain_type="refine",
        verbose=False,
        question_prompt=question_prompt,
        refine_prompt=refine_prompt,
    )

    try:
        text = chain({"input_documents": job_doc, "question": query, "token_max": token_limit-500},return_only_outputs=True)['output_text']
    except:
        logging.info('Map reduce refine chain encountered error. Return truncated text.')
        text = truncated_text
                        
    return text