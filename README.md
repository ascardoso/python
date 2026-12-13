# Python Scripts (and some Arduino code in C++)
Helpful scripts in Python (made via chatGPT) <br>
Working on macOS 26.6.2, Python 3.13.14

***  Make sure requirements are fulfilled 
<p>pip3 install -r /path/to/requirements.txt

<b>. WebViewerEditor.py</b> reads a bookmark.html file, de-dupes entries. Selecting one will display its contents. Allows for check validation (404) and removal of those sites, plus using a Json-file to save state (working site or not)

<b>. FileViewer.py</b> Asks for a folder to be opened/selected, then lists all files on its left pane, selecting one will display its contents. Editing, search and sorting enabled. Supports .txt, .rtf, .rtfd, .html, .pdf, .png, .jpg and other text and image files. file_viewer_cli.py allows for initial folder to be passed as an argument

<b>. ExportMessages.py</b> is a macOS utility that reads the local Apple Messages `chat.db` database and exports conversations to human-readable text files. It can identify contacts/conversations, recover message text, preserve dates and sender names, and export associated attachments when their local files can be resolved. Run with --all or a given contact.

<b>. Spectrogram.py</b> Loads a WAV recording and analyzes its audio spectrum to find the fundamental frequency (F₀) and harmonics.
And displays a large spectrogram, FFT spectrum, and numbered harmonic frequencies for visual analysis.   

<b>. Outliner.py</b> lets you create, edit, organize, and save hierarchical threads with nested subthreads and associated text.
It also supports opening, saving, and printing complete outlines, including all nested content.


***  To run these scripts from terminal place them in a folder that is in PATH and run 'chmod +x <script>'
