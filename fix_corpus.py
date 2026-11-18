import glob
import re
import os

target = os.path.join(os.getcwd(), 'data', 'synthetic', '**', '*.html')
html_files = glob.glob(target, recursive=True)

fixed_count = 0

for filepath in html_files:
    with open(filepath, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # 1. Supprime toutes les variantes mal formatées de la balise
    clean_content = re.sub(r'<meta[^>]*name="synthetic"[^>]*>', '', content)
    
    # 2. Injecte la chaîne exacte exigée par le compilateur
    if '</head>' in clean_content:
        new_content = clean_content.replace('</head>', '    <meta name="synthetic" content="true">\n</head>')
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(new_content)
        fixed_count += 1

print(f"-> Correction stricte terminée. {fixed_count} fichiers HTML mis à jour.")