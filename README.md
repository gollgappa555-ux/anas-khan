# DocuVault - Document Management System

A complete document management system built with **HTML, CSS and JavaScript** on the frontend and **Python (Flask)** on the backend. Document details are stored in a **MySQL database running in XAMPP**, and uploaded files are saved in a local `storage/uploads` folder.

## Features

- Upload documents with drag and drop or the file picker.
- Store title, description, category and tags for every document.
- Search by title, file name, description or tag.
- Filter by category and file type; sort by date, title or size.
- List view and card grid view.
- Preview PDFs, images, text files and CSV files inside the app.
- Download files with their original file names.
- Edit document details and mark documents as favorites.
- Move documents to Trash, restore them, or delete them permanently.
- Create your own categories with custom colors.
- Summary cards, recent activity list and storage-by-category chart.
- Works on desktop, tablet and phone screens.

## Tech stack

| Layer | Technology |
| --- | --- |
| Frontend | HTML5, CSS3, plain JavaScript (no framework) |
| Backend | Python 3, Flask |
| Database | MySQL / MariaDB from XAMPP, accessed with PyMySQL |
| File storage | Local folder, `storage/uploads` |

The frontend is served by Flask. XAMPP Apache is only needed if you want to use phpMyAdmin; XAMPP MySQL must be running.

## Requirements

- XAMPP with MySQL (default port `3306`)
- Python 3.10 or newer
- pip

## Setup with XAMPP

1. Open the **XAMPP Control Panel** and start **MySQL**. Start **Apache** too if you want to use phpMyAdmin.
2. Open a terminal in this project folder.
3. Create a virtual environment and install the Python packages:

   **Windows (Command Prompt or PowerShell):**
   ```bat
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

   **macOS / Linux:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

4. Create the database and tables:

   ```bash
   python init_db.py
   ```

   This creates the `docuvault` database, the `categories`, `documents` and `activity_log` tables, and six starter categories: Finance, Human Resources, Legal, Projects, Reports and Others.

   **Alternative using phpMyAdmin:** open <http://localhost/phpmyadmin>, click **Import**, choose `database/schema.sql`, and click **Go**. You can skip `python init_db.py` in that case.

5. Start the app:

   ```bash
   python app.py
   ```

6. Open <http://127.0.0.1:5000> in your browser.

The default settings match a standard XAMPP install: host `127.0.0.1`, port `3306`, user `root`, empty password, database `docuvault`.

### Change the database settings

If your MySQL user has a password or you use a different port, copy `.env.example` to `.env` and edit it:

```env
DB_HOST=127.0.0.1
DB_PORT=3306
DB_USER=root
DB_PASSWORD=your_password
DB_NAME=docuvault
```

Other settings in `.env`:

| Variable | Default | Purpose |
| --- | --- | --- |
| `HOST` | `127.0.0.1` | Address for the Flask server |
| `PORT` | `5000` | Port for the Flask server |
| `MAX_UPLOAD_MB` | `25` | Largest file a user can upload |
| `STORAGE_QUOTA_MB` | `1024` | Total storage quota for all files |
| `STORAGE_DIR` | `storage/uploads` | Folder for uploaded files |

If you change `DB_NAME`, also change the database name in `database/schema.sql`.

## How it works

- Python exposes a JSON API under `/api/...`.
- The browser loads `templates/index.html`, `static/css/styles.css` and `static/js/app.js`.
- The database stores document details, categories and the activity log. It does **not** store the file contents in a BLOB.
- Each uploaded file is saved on disk under a random name. The original file name is kept in the database for downloads.
- Download and preview requests go through Python, so files in `storage/uploads` cannot be opened directly from the web.

### Database tables

| Table | What it stores |
| --- | --- |
| `categories` | Category name, color and creation time |
| `documents` | Title, description, category, tags, file details, favorite flag, trash flag and timestamps |
| `activity_log` | Recent uploads, edits, trash actions, restores and permanent deletes |

### API endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/overview` | Counts, storage use, categories, recent activity |
| `GET` | `/api/documents` | List documents. Query: `view`, `search`, `category`, `type`, `sort` |
| `POST` | `/api/documents` | Upload a document (`multipart/form-data`) |
| `PATCH` | `/api/documents/<id>` | Update title, description, category or tags |
| `POST` | `/api/documents/<id>/favorite` | Add or remove a favorite |
| `GET` | `/api/documents/<id>/download` | Download a file. Add `?inline=1` for preview |
| `DELETE` | `/api/documents/<id>` | Move a document to Trash |
| `POST` | `/api/documents/<id>/restore` | Restore a document from Trash |
| `DELETE` | `/api/documents/<id>/permanent` | Delete a document and its file permanently |
| `POST` | `/api/categories` | Create a category |

Views: `all`, `recent` (last 7 days), `favorites`, `trash`. Sorts: `recent`, `oldest`, `name`, `size`.

### Upload rules

- Allowed types: `pdf`, `doc`, `docx`, `xls`, `xlsx`, `ppt`, `pptx`, `txt`, `csv`, `md`, `rtf`, `odt`, `ods`, `odp`, `jpg`, `jpeg`, `png`, `gif`, `webp`, `zip`.
- Default maximum file size: 25 MB.
- Default storage quota: 1024 MB. Files in Trash still count toward the quota until they are deleted permanently.
- Empty files, blocked file types and files that exceed the size or storage limit are rejected by the backend.

## Project structure

```text
.
├── app.py                  Flask app and API routes
├── db.py                   MySQL connection helpers
├── init_db.py              Creates the database from schema.sql
├── requirements.txt        Python packages
├── .env.example            Example configuration
├── database/
│   └── schema.sql          Database, tables, indexes and starter categories
├── static/
│   ├── css/styles.css      All styles and responsive rules
│   ├── js/app.js           Frontend logic (fetch API, upload, dialogs)
│   ├── fonts/              Local Plus Jakarta Sans font
│   └── favicon.svg
├── storage/
│   └── uploads/            Uploaded files (created at runtime)
└── templates/
    └── index.html          Main page and dialog markup
```

## Troubleshooting

**"Could not connect to MySQL" when running `python init_db.py`**
- Start MySQL in the XAMPP Control Panel.
- Check that MySQL uses port `3306` in XAMPP (Config → my.ini or the XAMPP MySQL port setting).
- If you set a MySQL root password, add it as `DB_PASSWORD` in `.env`.

**The page loads but shows "Could not load documents"**
- The API cannot reach MySQL. Start MySQL in XAMPP and run `python init_db.py` once.

**"Access denied for user 'root'@'localhost'"**
- Your XAMPP root user has a password. Add it to `.env` as `DB_PASSWORD`.

**Reset the database**
- Stop the app, drop the `docuvault` database in phpMyAdmin (or run `DROP DATABASE docuvault;`), delete the files in `storage/uploads` except `.gitkeep`, then run `python init_db.py` again.

## Notes

- DocuVault has no login screen. It is meant for local or trusted network use. Add authentication and HTTPS before you put it on the public internet.
- The Flask development server is fine for local use. For a shared server, run it with a production WSGI server such as Waitress or Gunicorn.
