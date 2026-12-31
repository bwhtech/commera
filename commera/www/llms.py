from commera.discovery.llms_txt import LlmsTxt


def get_context(context):
	context.no_cache = 1
	context.content = LlmsTxt().get_index()
