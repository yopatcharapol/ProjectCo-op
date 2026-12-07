Option Explicit
On Error Resume Next

If WScript.Arguments.Count < 2 Or (WScript.Arguments.Count Mod 2) <> 0 Then
    WScript.Echo "Usage: cscript //nologo export_word_pdf.vbs <input.docx> <output.pdf> [<input2.docx> <output2.pdf> ...]"
    WScript.Quit 2
End If

Dim word, doc, sec, hdr, idx, docxPath, pdfPath, exitCode
exitCode = 0

Set word = CreateObject("Word.Application")
If Err.Number <> 0 Then
    WScript.Echo "WORD_CREATE_ERROR: " & Err.Number & " " & Err.Description
    WScript.Quit 1
End If

word.Visible = False
word.ScreenUpdating = False
word.DisplayAlerts = 0 ' wdAlertsNone
word.AutomationSecurity = 3 ' msoAutomationSecurityForceDisable
word.Options.ConfirmConversions = False
word.Options.SaveNormalPrompt = False

For idx = 0 To WScript.Arguments.Count - 1 Step 2
    docxPath = WScript.Arguments(idx)
    pdfPath = WScript.Arguments(idx + 1)

    Err.Clear
    ' Open(FileName, ConfirmConversions, ReadOnly, AddToRecentFiles)
    Set doc = word.Documents.Open(docxPath, False, True, False)
    If Err.Number <> 0 Then
        WScript.Echo "WORD_OPEN_ERROR: " & docxPath & " -> " & Err.Number & " " & Err.Description
        exitCode = 2
        Exit For
    End If

    doc.Fields.Update
    For Each sec In doc.Sections
        For Each hdr In sec.Headers
            hdr.Range.Fields.Update
        Next
    Next

    Err.Clear
    ' 17 = wdExportFormatPDF
    doc.ExportAsFixedFormat pdfPath, 17, False, 0, 0, 1, 1, 0, True, True, 1, True, True, False
    If Err.Number <> 0 Then
        WScript.Echo "WORD_EXPORT_ERROR: " & pdfPath & " -> " & Err.Number & " " & Err.Description
        doc.Close False
        exitCode = 3
        Exit For
    End If

    doc.Close False
    Set doc = Nothing
    WScript.Echo "OK_EXPORTED_PDF: " & pdfPath
Next

word.Quit False
Set word = Nothing
WScript.Quit exitCode
