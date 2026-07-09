import sys
sys.stdout.reconfigure(encoding='utf-8')

from app.rag.chroma_client import ChromaClient

c = ChromaClient.get_or_create_collection('tech_docs')
print('collection count:', c.count())

all_data = c.get(limit=5)
print('total in get:', len(all_data['documents']))

for i in range(min(3, len(all_data['documents']))):
    doc = all_data['documents'][i]
    meta = all_data['metadatas'][i]
    print(f'\n--- doc {i} ---')
    print('metadata:', meta)
    print('content preview:', doc[:300])
