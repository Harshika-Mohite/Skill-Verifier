# 1. Create virtual environment (recommended)
python -m venv venv

# 2. Activate it
# Windows:
venv\Scripts\activate
# Mac/Linux:
source venv/bin/activate

# 3. Install everything perfectly
pip install --upgrade pip
pip install -r requirements.txt

# 4. (Windows only) Install Poppler → add to PATH
# Download from: https://github.com/oschwartz10612/poppler-windows/releases/latest
# Extract → add "Library\bin" folder to System PATH

# 5. Run the app
python app.py