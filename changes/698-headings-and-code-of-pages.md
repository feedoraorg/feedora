### Fixed

- Headings of sites that indent their pages, such as every heading of the Hugging Face blog, are headings again. They showed as code under an empty line. **Re-fetch article** corrects an article already read. The `#` that links a heading to itself is left out, and a heading that is itself such a link is no longer lost.
- Code in an article keeps its lines and blank lines, also when the site colors it word by word, as PyPI, Packagist and GitHub do. The lines ran together as text. The names in the code of nodejs.org, which are buttons there, are no longer lost.
- A message of a mailing list keeps its paragraphs.
