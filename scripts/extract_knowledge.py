import os
from docling.document_converter import DocumentConverter

def extract_knowledge():
    docs_dir = "docs"
    converter = DocumentConverter()
    
    knowledge_base = ""
    
    for filename in os.listdir(docs_dir):
        if filename.endswith(".pdf"):
            print(f"Processing {filename}...")
            file_path = os.path.join(docs_dir, filename)
            try:
                result = converter.convert(file_path)
                markdown_content = result.document.export_to_markdown()
                knowledge_base += f"\n\n# Document: {filename}\n\n{markdown_content}"
                print(f"Successfully processed {filename}")
            except Exception as e:
                print(f"Error processing {filename}: {e}")
                
    # Save to a file
    with open("docs/knowledge_base.md", "w") as f:
        f.write(knowledge_base)
    print("Knowledge base saved to docs/knowledge_base.md")

if __name__ == "__main__":
    extract_knowledge()
