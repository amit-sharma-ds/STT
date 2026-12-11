# Hindi Audio Transcriber

A Streamlit app that accepts an audio file, sends it to Deepgram Nova-3, and shows an editable Hinglish transcript with speaker labels. Download the result as a text file or PDF.

## Run locally

1. Create and activate a Python virtual environment.
2. Install dependencies:

   ```powershell
   python -m pip install -r requirements.txt
   ```

3. Set your Deepgram API key in PowerShell:

   ```powershell
   $env:DEEPGRAM_API_KEY = "your-deepgram-api-key"
   ```

4. Start the app:

   ```powershell
   streamlit run main.py
   ```

The app also reads `DEEPGRAM_API_KEY` from Streamlit Secrets. Never commit API keys to GitHub. If a key has been shared or committed, revoke it and create a replacement.

## Deploy on Streamlit Community Cloud

1. Push this repository to GitHub.
2. In [Streamlit Community Cloud](https://share.streamlit.io/), create a new app and select this repository, the `main` branch, and `main.py`.
3. In the app's **Advanced settings → Secrets**, add:

   ```toml
   DEEPGRAM_API_KEY = "your-deepgram-api-key"
   ```

4. Deploy the app. Streamlit Cloud installs packages from `requirements.txt`.

## Name correction

Add correct spellings in the sidebar, separated by commas. The app supplies these names to Deepgram as keyterms and normalizes common trailing-vowel variants (for example, `Akshaya` to `Akshay` and `Rahula` to `Rahul`). Review the editable transcript before downloading.