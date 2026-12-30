import unicodedata


def to_ascii_digits(text: str | None) -> str | None:
	if not text:
		return text
	return "".join(str(unicodedata.decimal(char)) if char.isdecimal() else char for char in text)
