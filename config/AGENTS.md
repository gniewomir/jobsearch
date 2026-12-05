# Description correct configuration syntax and intended meaning - not behaviour of consumers 

## blacklist.txt, green.txt, red.txt 
* lines starting with # are comments and should be ignored 
* empty lines should be ignored 
* multiple values with OR relation will be separated by |
* multiple values with AND relation will be separated by ;
* line cannot contain both | and ;
* values containing whitespace should be wrapped in double quotes
* a value matches when it appears as a whole word (whitespace/punctuation-delimited), not as a substring of a larger word
* all specified values will be looked for in a case insensitive manner
* if file does not adhere to these rules it is a fatal error 

## blacklist_*.txt
* list of keywords that will skip job from output per context if present

## whitelist.txt
* list of keywords that will skip job from output per context if missing

## green.txt
* list of keywords that will award job with higher score - sorting it higher

## red.txt
* list of keywords that will award job with lower score - sorting it lower

## search.txt
* list of search queries to scrape from