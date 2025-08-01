

def calc_fiscal_year(x,start_month,start_year):

	"""
	:param: x - dataframe
	:param: start_month - Column in dataframe that contains start month
	"""

	if x[start_month] >= 10:
	    x['start_year'] = x[start_year] + 1
	else:
	    x['start_year'] = x[start_year]

	return x