# From screenplay to take or cartoon

## Try a short script

Use the sample below with two distinct characters. In the disposable Preview Scripts demo, choose Me for MAYA and River for MAX. This is invented practice dialogue.

    INT. STATION - DAY

    Maya notices an envelope on the bench.

    MAYA (quietly): Did you leave this here?
    MAX: I thought it was yours.

    EXT. PLATFORM - DAY

    MAYA
    Wait. There's a name on the back.

## Scenes and Takes

Open Scenes → Import script to keep an entire script for reuse. Choose a UTF-8 TXT or Fountain file, a DOCX document, or paste text. For PDFs, paste selectable text and check the line breaks. Review the detected lines before saving. Select the role you play. A new scene appears in the library. Importing never replaces a previous scene.

When filming only one section, open Takes → Import script for a take, choose the saved full script and select the matching heading. Save and select for take creates a separate scene for the excerpt and selects it for your next video upload. Confirm the scene and role before sending the take. The line checker uses your chosen role. A whole script is usually a poor match for a single short take.

## Make

1. Open Make → Cartoon from script. Pick a saved scene, select a file or paste text. A scene editor also has Use this script in Make.
2. Check the scope and dialogue. Edit the text and choose Review script again if needed. Start a section with INT., EXT., INT/EXT, I/E or SCENE. Each speaking section starts a new shot. A seventh line or a fifth distinct speaker starts another shot.
3. Match each role to a different ready character. Choose Me to record the part yourself. A character without a voice may need recording too. If you need another character, save the text under Scenes first, prepare them in Library, then return to Make.
   Each line shows a face and a pose chosen from the script (`selftape/acting.py`: its directions at once, then the describe helper reads the whole conversation). Change any before saving. Only the drawn version uses them.
4. Choose Create new storyboard. This saves a new project and never submits a job. You can open Imported script and roles to see the original selection and mapping. Subsequent edits to the original scene do not change the cartoon.
5. Edit the shot cards. Headings provide starting place descriptions. Check the setting and framing. Add movement from the action paragraphs, create silent shots manually and correct speaker placement. The importer does not infer blocking or camera direction.
6. Preview saved storyboard uses existing audio or timed captions. Make the voices submits a real ROG production job. Review the preview again before choosing Make the drawn version or Make the animated version.

## Format and limits

Use NAME followed by a colon and speech, or an uppercase character cue on its own line. Separate action from dialogue with blank lines. Put short performance notes in parentheses. The reader recognizes common screenplay conventions, not every Fountain extension. DOCX imports main-body text without layout or pictures. Check headers, tables, all-capital dialogue and unusual formatting carefully. If an action appears as speech, separate it with a blank line and review again.

The file limit is 8 MB. Scripts may contain up to 200,000 characters. Make supports 60 shots per project, 400 characters per line, 60 per delivery note and 100,000 characters of generated script. Use one scene or act at a time when needed. Sections with no speech are flagged in preview and need manual shot cards. Only the chosen section is retained when importing an excerpt. Use original or permitted scripts.

Captions show a phrase at a time, about two rows, timed to the spoken words. Both kinds of cartoon use `captions()` in `pipeline/animate_script.py`. If speech recognition is unavailable, each line's time is shared out by length and the film is still made.
