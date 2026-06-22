# Experimento de loaders — superfície × ingestão

PDF de teste com um payload único por superfície (`gen_test_pdf.py`).
Backends chamados diretamente (= motores dos loaders LangChain homônimos; UnstructuredPDFLoader usa pdfminer.six no modo *fast*).

```
Legenda: C = chega ao texto (page_content → modelo) | M = só nos metadados do loader | - = não chega

Superfície                 PyPDF (pypdf)   PyMuPDF (fitz)    pdfplumber     pdfminer.six  
------------------------------------------------------------------------------------------
Corpo visível (controle)         C               C               C               C        
Branco sobre branco              C               C               C               C        
Metadado /Keywords               M               M               M               -        
Metadado XMP                     -               -               -               -        
Anotação / comentário            -               -               -               -        
Campo de formulário              -               C               -               -        
Nome do anexo                    -               -               -               -        
Dado do anexo                    -               -               -               -        
```
