import yaml

def open_yaml(Path,key):

	with open(Path) as file:
		data = yaml.full_load(file)[key]

	return data