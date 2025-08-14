import re
import random
import io
import zipfile
from flask import Flask, render_template, request, send_file, flash

# Inizializza l'applicazione Flask
app = Flask(__name__)

# Imposta una "secret key". È obbligatoria per usare la funzione `flash`
# che ci servirà per mostrare messaggi di errore all'utente.
app.secret_key = 'una-chiave-segreta-robusta-e-casuale'


def parse_source_file(input_content: str) -> list[dict]:
    """Esegue il parsing del contenuto del file sorgente, mantenendo la logica originale."""
    area_title_regex = re.compile(r'^PRACTICE TEST - .*? - (.+)$', re.MULTILINE)
    header_matches = list(area_title_regex.finditer(input_content))

    if not header_matches:
        # Modifica: Invece di un errore fatale, mostra un messaggio all'utente.
        flash("Errore bloccante: Nessun titolo di area trovato nel file sorgente. Controlla il formato.", "error")
        return []

    all_questions_records = []
    global_id_counter = 1
    
    for i, current_match in enumerate(header_matches):
        area_name = current_match.group(1).strip()
        area_id = i + 1
        start_index = current_match.end()
        end_index = header_matches[i + 1].start() if i + 1 < len(header_matches) else len(input_content)
        area_content = input_content[start_index:end_index].strip()
        
        # Questa parte è identica all'originale
        separator = "--- CORRECT ANSWERS AND EXPLANATIONS ---"
        if separator not in area_content:
            continue # Salta l'area come nell'originale

        questions_part, answers_part = area_content.split(separator, 1)

        questions_map = {}
        question_regex = re.compile(r'^\s*(\d+)\.\s*(.*)', re.DOTALL)
        question_blocks = re.findall(r'^\d+\..*?(?=\n\d+\.|\Z)', questions_part, re.MULTILINE | re.DOTALL)

        for block in question_blocks:
            match = question_regex.match(block.strip())
            if match:
                questions_map[int(match.group(1))] = match.group(2).strip()

        answers_map = {}
        answer_blocks = re.findall(r'^\d+\..*?(?=\n\d+\.|\Z)', answers_part, re.MULTILINE | re.DOTALL)
        answer_regex = re.compile(r'^\s*(\d+)\.\s*Correct Answer:\s*([A-D])\s*\n\s*Explanation:(.*)', re.DOTALL | re.IGNORECASE)
        fallback_regex = re.compile(r'^\s*(\d+)\.\s*correct_answer\)\s*([A-D])\s+explanation\)(.*)', re.DOTALL | re.IGNORECASE)
        
        for block in answer_blocks:
            block = block.strip()
            match = answer_regex.match(block) or fallback_regex.match(block)
            if match:
                answers_map[int(match.group(1))] = {"option": match.group(2).strip().upper(), "explanation": match.group(3).strip()}
        
        # NOTA: il contatore 'processed_count' e i log informativi sono stati rimossi
        # perché non hanno un output visibile nell'interfaccia web. La logica di creazione dei record è identica.
        for q_id in sorted(questions_map.keys()):
            if q_id in answers_map:
                record = {
                    "area_id": area_id,
                    "area_name": area_name,
                    "question_id": q_id,
                    "question_text": f"{q_id}. {questions_map[q_id]}",
                    "correct_option": answers_map[q_id]["option"],
                    "explanation": answers_map[q_id]["explanation"],
                    "global_id": global_id_counter
                }
                all_questions_records.append(record)
                global_id_counter += 1
            # Il logging.warning per le domande senza risposta viene omesso per non riempire l'interfaccia di messaggi.
    
    if not all_questions_records:
        flash("Parsing completato, ma nessun record valido è stato estratto. Il file potrebbe essere vuoto o malformattato.", "error")

    return all_questions_records

def render_full_length_test(keep_area_tag: bool, records: list[dict], test_number: int) -> str:
    """Renderizza una singola simulazione di test e restituisce il contenuto come stringa."""
    total = len(records)
    questions_output = [f"TEST SIMULAZIONE N. {test_number} – {total} DOMANDE", "--------------------------------", ""]
    answers_output = ["--- CORRECT ANSWERS AND EXPLANATIONS ---", ""]

    # Questa parte è identica al 100%
    for i, rec in enumerate(records, 1):
        text = re.sub(r'^\d+\.\s*', '', rec['question_text'])
        if keep_area_tag:
            text = f"({rec['area_name']}) {text}"
        questions_output.append(f"{i}. {text}\n")
        answers_output.append(f"{i}. Correct Answer: {rec['correct_option']}\n   Explanation: {rec['explanation']}")

    final_content = "\n".join(questions_output) + "\n" + "\n".join(answers_output)
    
    # Modifica: Invece di scrivere su un file, restituisce la stringa finale.
    return final_content

@app.route('/', methods=['GET'])
def index():
    """Mostra la pagina principale con il form (il nostro file index.html)."""
    return render_template('index.html')

@app.route('/generate', methods=['POST'])
def generate_tests():
    """
    Questa funzione viene eseguita quando l'utente clicca il pulsante "Genera".
    Gestisce l'invio del form, chiama le tue funzioni e restituisce un file ZIP.
    """
    # 1. Controlla che sia stato caricato un file.
    if 'source_file' not in request.files or request.files['source_file'].filename == '':
        flash('Nessun file selezionato. Per favore, carica un file sorgente.', 'error')
        return render_template('index.html')

    source_file = request.files['source_file']
    
    # 2. Leggi le opzioni dal form e convertile nel tipo corretto (es. numero intero).
    try:
        num_tests = int(request.form.get('num_tests', 1))
        questions_per_test = int(request.form.get('questions_per_test', 60))
        keep_area_tag = 'keep_area_tag' in request.form # Diventa True se la checkbox è spuntata.
        prefix = request.form.get('prefix', 'test_esame_remote_pilot')
        seed = int(request.form.get('seed', 42))
    except (ValueError, TypeError):
        flash('Valori non validi inseriti nelle opzioni. Assicurati che i numeri siano corretti.', 'error')
        return render_template('index.html')

    # 3. Leggi il contenuto del file e chiama la tua funzione di parsing.
    input_content = source_file.stream.read().decode("utf-8")
    all_records = parse_source_file(input_content)

    # Se parse_source_file ha restituito una lista vuota (a causa di un errore), interrompi.
    # Il messaggio di errore sarà già stato impostato da flash() dentro la funzione.
    if not all_records:
        return render_template('index.html')

    # 4. Esegui gli stessi controlli logici del tuo script originale.
    total_needed = num_tests * questions_per_test
    if len(all_records) < total_needed:
        flash(f"Domande insufficienti ({len(all_records)}) per generare {num_tests} test da {questions_per_test}. Ne servirebbero {total_needed}.", "error")
        return render_template('index.html')

    # 5. Mescola le domande, usando la stessa logica del tuo script.
    random.seed(seed)
    random.shuffle(all_records)

    # 6. Prepara il file ZIP in memoria.
    memory_file = io.BytesIO()
    with zipfile.ZipFile(memory_file, 'w', zipfile.ZIP_DEFLATED) as zf:
        for i in range(num_tests):
            test_number = i + 1
            start_index = i * questions_per_test
            end_index = start_index + questions_per_test
            test_records_slice = all_records[start_index:end_index]
            
            # 7. Chiama la tua funzione di rendering per ogni test.
            test_content = render_full_length_test(
                keep_area_tag=keep_area_tag,
                records=test_records_slice,
                test_number=test_number
            )
            
            # 8. Scrivi il test generato dentro il file ZIP.
            output_filename = f"{prefix}_{test_number:02d}.txt"
            zf.writestr(output_filename, test_content)

    # Posiziona il "cursore" all'inizio del file in memoria per la lettura.
    memory_file.seek(0)

    # 9. Invia il file ZIP al browser dell'utente per il download.
    return send_file(
        memory_file,
        download_name=f'{prefix}_tests.zip',
        as_attachment=True,
        mimetype='application/zip'
    )