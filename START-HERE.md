# Council Archive: Bristol, Birmingham and other councils

A local browser app for downloading council papers, searching inside PDFs and recording when document links appear. The browser interface uses JavaScript and the local server uses Python.

## Finding your way around

The menu on the left has nine sections. Each section's options run across the top of the main screen. Numbers in the menu show what is waiting. While the app is working, a strip at the top shows progress and a **Stop** button. The foot of the menu shows when you last checked.

**To do** opens first. **What to do next** lists the jobs waiting, in order: meetings to collect, the decisions register to read, downloaded papers to file and new papers to save. A job disappears when it is done. The register is suggested again a day after you last read it, or sooner if notices are waiting to be read. The register is always on the page, with when you last checked it: when it is not due, it sits below the list, unnumbered. **Council pages**, at the foot, links to the forward plans and the meetings calendar, with when the app last read each. **New finds** shows what turned up in the last seven days.

**Meetings** lists each meeting and whether your archive has been brought up to date since its papers were due.

- **Needs collecting**, **Not due yet** and **Done** sort the meetings by status. **Open meeting page** opens the council's page in your usual browser, where you can click the Chrome button to save everything on it. **I've checked it** and **Cancelled** take a meeting off the list, with an Undo.
- **All meetings** lists every known meeting for the dates you choose. Tick several, or none to act on all shown, and use the buttons above the list to check them, add missing papers or save a ZIP.
- The committee filter applies to all four options. **Show papers** on any meeting lists its papers so you can tick some.

**Papers** has three options.

- **New** lists papers found recently, grouped by meeting. "Appeared between A and B" means the link was absent at one check and present at the next. **Check the council website now** reads each committee's current page and its recent and upcoming meetings, and downloads anything new. Open **Choose what to check** to narrow it.
- **Late and removed** lists papers that appeared after the deadline and papers that have gone from a meeting page.
- **Add downloaded papers** files papers you saved yourself into the right meeting.

**Decisions** (ModernGov councils only) follows the council's register of decisions taken by officers under delegated powers. See [Officer decisions](#officer-decisions) below. **Forthcoming** shows what the council plans to decide and when: see [Forthcoming decisions](#forthcoming-decisions).

**Contracts** shows the council's tenders and contracts from the government's Find a Tender site: see [Contracts](#contracts).

**Accounts** holds your list of documents to ask for when the accounts are open for inspection, and a search over the council's payments: see [Accounts](#accounts).

**People** keeps track of senior officers and where they move to: see [People](#people).

**Search** looks inside papers and decision notices already in your archive, together or separately. **Everything** also covers contracts. Open **Narrow to some papers** to filter by committee and meeting date, or to change the order. These filters only fit papers, so while one is set **Everything** shows papers only; **Clear filters** brings the rest back. Tick **Search all my councils** to look everywhere at once: each result names its council, and a line above the results says how much is saved for each one. Committee filters and selecting papers for a ZIP only work within one council.

**Tools** has four options. **Set-up** holds the Chrome button, watch-words, automatic checks and email alerts. **Problems** lists papers and pages that could not be retrieved. **Upkeep** refreshes the full meeting list, reads scanned pages, adds PDFs you copied in yourself and checks the website connection. **History** shows past checks, replaced PDFs and the activity log.

**Selecting several papers.** Tick papers on any screen; the selection stays as you move around and appears in the bar at the bottom. **Download to archive** fetches the ticked papers you do not have yet. **Save as ZIP** saves copies of the ticked papers that are in your archive, named by meeting date, title and committee (up to 500 papers or 2 GB per ZIP; larger selections are split). Changing council clears the selection.

## If you already installed the Bristol version

Let any current OCR run finish before upgrading. Close the launcher, extract this ZIP, and copy the contents of council-archive-web into your existing Council Archive Web application folder beside app.py and Start-Archive.bat. Replace application files and merge the templates folder. Keep your settings, .venv and archive folders. Do not put the new application folder inside the old one. Run Setup-Windows.bat, then Start-Archive.bat and refresh the browser. Your downloaded PDFs, search index and completed OCR results are retained.

Double-click Start-Archive.bat. If the old settings.json is present and no new council configuration exists, the app imports your Bristol folder setting automatically. Otherwise use Add council, choose Bristol and paste the full path to your existing local-authority-tools folder. Select the folder containing data, scrapers and config. Existing PDFs, CSVs, search records and publication observations are retained. Your old scripts remain available and are not modified.

There is no need to download the Bristol archive again. Use Add saved PDFs to search to refresh its search if needed. The new app stores its council settings in councils-local.json next to app.py. Each archive also receives a small council-profile.json marker to prevent attaching it to the wrong council. The website address in the new profile is authoritative; editing the older councils.yaml does not change the new profile.

## Starting from scratch on Windows

1. Extract the ZIP into a normal folder, such as Documents\CouncilArchiveApp.
2. Install Python 3.10 or newer if needed. Double-click Setup-Windows.bat. Setup needs an internet connection and installs dependencies into a separate .venv.
3. Double-click Start-Archive.bat. Leave the launcher window open while using the app.
4. Choose a council in the setup form. Leave Archive folder blank to create its archive automatically under the app's archives folder. An existing toolkit is not required.
5. Click Save council. Open **Tools → Upkeep → Check website** and look at the result. The activity log is under **Tools → History**.
6. For a new archive, open **Tools → Upkeep → Refresh full meeting list** to find meetings from every year. This downloads no papers.
7. Open **Meetings → All meetings**, choose committees and dates, and click **Add missing papers to archive**. Or use **Papers → New → Check the council website now** with the dates you want. Papers are downloaded and added to search automatically.
8. From then on, start at **To do**. You can also turn on automatic checks under **Tools → Set-up**.

Later, open Start-Archive.bat and select the council from the dropdown. Avoid running two app copies against the same archive. If your PDFs are in OneDrive, make them available locally.

## Adding Birmingham

Click Add council, choose Birmingham City Council and leave the archive folder blank, or supply a new empty folder. Save, check the website, refresh the full meeting list and download from Meetings → All meetings. Its archive is kept separate from Bristol. The preset uses https://birmingham.cmis.uk.com/birmingham/ and the CMIS reader.

The CMIS reader follows committee categories, committee detail pages, their linked pagination pages and meeting pages. It recognises Document.ashx links, checks the returned content is a PDF, and stores URLs with each download.

## Adding another local authority

Choose Another council and enter its name, a short identifier such as leeds, its website system (ModernGov or CMIS) and the committee homepage URL. Use the council's committee portal rather than its general homepage. Leave the archive folder blank for a new archive, save and run Check website.

The supported readers recognise these families of URL patterns:

- ModernGov: ieListMeetings.aspx committee pages, ieListDocuments.aspx meeting pages, PDF and mgconvert2pdf links.
- CMIS: committee category pages, ViewCMIS_CommitteeDetails, ViewMeetingPublic and Document.ashx links.

A matching system is a starting point, not a guarantee that every council's variant works. Check website checks at most 6 listing pages and 3 meeting pages, with a 15-second timeout per page. It skips Earlier/Later pagination during this sample, reports accessible and refused pages separately with their addresses, and continues after individual failures. It does not download PDFs, change the saved meeting catalogue or preview, or record publication observations. Use Tools → Upkeep → Refresh full meeting list for full discovery. A future meeting may have no documents. Review the log before a full download. Unsupported systems require another reader in readers.py; changing the council name will not make them work.

To correct a profile's URL or folder, close the app and edit its entry in councils-local.json. Do not change a council identifier or point it at another council's archive. A profile-editing screen is not included yet.

## Sharing the tool

Point people to the GitHub page, https://github.com/stillawake17/council-archive, where Code → Download ZIP gives a clean copy with no archive PDFs, personal folder paths or saved settings. Each recipient runs setup and adds their council. Do not zip your working installation, which can contain your own archives, histories and local settings.

Other councils using ModernGov or CMIS can use the same code and create a profile in the form. Have the first user of a new council check a few downloaded papers against the council's website. A complete Windows installer and automatic application updates are not included.

## Searching

Select a council and enter a word or quoted phrase, such as Newton or "Families First". Results show PDF page numbers, extracts and links to local PDFs and council sources. Use the committee filter where metadata is available. This version searches one council at a time.

Search covers PDFs under data/raw_documents and data/raw_constitutions, recursively. For papers you save by hand (for example from a council website that blocks automated tools), put each PDF in data/raw_documents/<committee name>/<meeting date, e.g. 2026-03-23>/ and choose Tools → Upkeep → Add saved PDFs to search; the committee and meeting date are then taken from the folder names, so committee and date filters work. A date at the start of the file name also works in place of the date folder. Add saved PDFs to search scans local files without accessing the council website. Changed and new files are indexed; missing files are removed from search, without deleting their source records.

Quoted phrases match adjacent words. Separate terms must occur on the same PDF page. This is keyword search, not AI question answering. Scanned pages may need OCR; use Check for problems → Make archive searchable after the one-time setup below. Warnings identify unreadable files and pages with no extractable text, but cannot identify every partially scanned page. Printed page numbers may differ from PDF page numbers. Existing metadata is only attached where filename matching is unambiguous.

## Checking publication and replacement dates

Every check (from Papers or Meetings) records the first time each PDF link appears on each successfully checked meeting page. It preserves the meeting-page HTML, check time and checksum. The first check is a baseline, not a historical publication date. Subsequent new links are shown with the interval between the previous successful check and discovery.

An interval means the link appeared on that monitored page between two checks. The PDF may have existed elsewhere earlier, and a link can appear before its download succeeds. Network failures and unrecognised meeting pages do not establish absence. Review download failures in the Activity log.

To investigate late papers, check shortly before the relevant deadline and again afterwards. An interval spanning the deadline cannot establish which side of it the link appeared. Council-stated publication dates, urgency explanations and applicable rules need separate examination. The app does not calculate legal deadlines or declare breaches. PDF creation dates and server modification dates are not substituted for publication dates.

Checking for replaced PDFs means downloading saved papers again (the recheck option of a check; not yet offered as a button). It compares their SHA-256 hashes with saved copies. Changed copies replace the current local version; the previous copy is preserved under data/archive_web/versions. Tools → History shows replacement detection times. These are detection times, not exact edit times. This operation transfers more data than an ordinary update. Normal downloads skip existing registered files.

Checks run when you click Check now, or on schedule if Automatic checks are on. The computer must be on and the app open during a check. On-screen observation and replacement lists show at most 500 records; complete histories remain on disk. Keep the computer clock correct and back up these histories.

## Officer decisions

ModernGov councils publish notices of decisions made by officers on a separate register (for Bristol, https://democracy.bristol.gov.uk/mgListOfficerDecisions.aspx). Each notice is a web page giving the decision maker, the decision, whether it is a key decision, whether it is subject to call-in, the date of the decision and the publication date. Only a few have PDFs attached.

Open **Decisions → Read the register** and click **Check officer decisions**. The app reads the register for notices published in the last 90 days, then reads each notice it has not seen before. It saves a copy of each notice page, keeps its text searchable under Decisions and Search, and downloads any attached PDF into your archive. Attached PDFs appear in **Search** under the committee name "Officer decisions". Notices published in the last two weeks are read again at each check, so a change of status or wording is noticed; every version of the page is kept. **Fetch all past decisions** reads the whole register back to its start. For Bristol that is over 1,300 notices and takes 30 minutes or more; you can stop it and it carries on from where it stopped next time.

The first check is a baseline. After that, each new notice shows "Appeared between A and B", worked out from this app's own checks of the register. A check counts as A only if it covered the notice's publication date. Each notice also shows how many days passed between the decision and its publication, using the two dates printed on the notice. For example, Bristol decision 3408 was made on 28 August 2026 and published on 21 September 2026, 24 days later. **Published late** shows notices published 7 or more days after the decision, or those that a check made after their stated publication date did not find. **No longer listed** shows notices that have gone from the register. You can also show only key decisions, or only notices that mention your watch-words. **Save list (.csv)** saves what is shown.

**If the council website refuses the app** (HTTP 403), open the register in Chrome and click the Chrome button, which reads 20 unread notices at a time. You can also add notices yourself: open **Add pages you saved yourself** under **Decisions → Read the register**. In your own browser, open the officer decisions register and each notice you want, and save each page with Ctrl+S as **Webpage, HTML only**. Save any attached PDF too, keeping its file name. Put them all in the folder the app shows (`data\saved_decisions` inside the archive folder), then click **Load saved pages**. Save the register page as well: the app uses it to match each notice to its number. Notices added this way show when you loaded them. They carry no "appeared between" times, because the app did not see them appear.

Once you have checked officer decisions once, automatic checks include them. Untick **Include officer decisions in automatic checks** to stop this.

None of these flags proves a rule was broken. The law asks for officer decision records to be made available, but the timing rules depend on the kind of decision and on your council's constitution.

Not every ModernGov council publishes an officer decisions register. If yours does not, the check says so and records nothing. The register's address and layout were checked for Bristol only.

## Who decided?

**Decisions → Who decided?** helps you estimate how many decisions councillors make, how many officers make, and how many go through both.

1. Read the register and the forward plans first, so the app has both lists.
2. Choose the dates and click **Draw a sample**. The app picks 50 officer notices and 50 committee items at random.
3. For each one, read the council's words and choose who decided. The app suggests an answer, but only yours counts. Tick **Hide the suggestion until I answer** if you want to judge it unaided.
4. The table shows your counts, with a range for the whole list once you have answered 10 of each kind. It also shows how often you agreed with the app.

Your answers are saved as you go, so you can stop at any time. **Save sample and answers (.csv)** keeps a copy you can publish or share for checking.

The results cover only published officer notices and items in committee forward plans. Most planning applications, licensing and unpublished day-to-day decisions are in neither list, so do not describe the results as covering every decision the council makes.

## Topic reports

**Search → Topic report** puts everything your archive holds on one topic into a single report. Type a name, with any other names for it after commas, such as `Bottle Yard, TBY2`. You can also choose dates. Each name is searched as an exact phrase, so list the different ways papers word a subject, such as `bridge maintenance, maintenance of bridges, bridge repairs`. The report appears below the form, and the page moves to it when it is ready. If nothing matches, the app says so and suggests close spellings from your papers: click one to make that report.

Every report has the same 14 sections in the same order, so you can compare one with another. An empty section says that nothing was found.

- The passages are copied from the council's documents and numbered to their source. The app does not write a summary. Read the source before you quote anything.
- **Who heard about it** shows each committee, and each officer post that issued a notice, on its own line. A mark for a meeting means the topic was in its papers, not that councillors discussed it.
- **Who decided** quotes each committee resolution and officer notice, and any wording that says who gave the authority. The app labels each outcome by its wording, and the label can be wrong.
- **Where the decisions came from** lists the "Proposal origin" printed on committee reports, and points out wording that may show a decision was already well advanced. These are prompts to read the paper, not evidence of intent.
- **Payments** includes only payments whose own description names the topic.

**Print or save as PDF** and **Save the report** keep a copy. A saved report links to the council's website, not to your own files.

## Accounts

**Payments** searches the council's published payments. For Bristol, click **Get the council's spending files** to collect every monthly file of spending over £500 since January 2020 and the purchase card files. The first time takes about five minutes; after that only new files are read. For other councils, save the files from the council's website and click **Add files you have saved**. The app reads .csv and .xlsx files that have a date, an amount and a supplier. A payment you already hold is not added twice. If the council publishes a corrected file, changed payments are added beside the originals.

**To inspect** is your list for the yearly inspection of accounts. Click **Ask to inspect** beside a payment, or beside a payment, contract or officer notice in a topic report, or add an item yourself. The app works out the financial year from the date. Check it: a contract signed in one year may be paid for in the next.

Anyone with an interest, and any journalist, can inspect the records for the year being audited, for one period of 30 working days. For the accounts of 2024/25 to 2027/28, larger councils must start that period on or before the first working day of July. The council publishes a notice with the dates. Enter them when you see it, because the app does not look for it.

**Write the request** turns the items still to ask for into a letter. Fill in the parts in square brackets and send it yourself. Your own note on why you want something is left out. For years whose inspection has closed, use a freedom of information request.

The list is kept in people.sqlite3 with your other notes, and the payments in spending.sqlite3 beside the search database.

## Forthcoming decisions

ModernGov councils publish forward plans listing the decisions each committee expects to make. Open **Decisions → Forthcoming**, click **Open the forward plans**, then click the Council Archive button in Chrome. The app finds every committee's plans for the year, reads each committee's latest plan, then works back through older ones, up to 20 plans a click. It saves the printed PDF of each plan too, so Search covers them. The automatic checks do not read forward plans.

For each item the app keeps the date it is due, the committee, the lead officer, whether it is exempt from publication, the date notice was published and the outcome once the council fills it in. For an earlier year, open a committee's page on the council site, choose the year, then click the button there.

The council keeps plan pages up to date after publishing them, so the latest plan of each committee is read again each time. The app records items added to or removed from a plan since you last read it, and dates that moved. **Dropped without an outcome** shows items that were in an earlier plan but not in that committee's latest one, with no decision shown. An item can be dropped because it was withdrawn, renamed or listed again under a new number, so this is not proof that a rule was broken.

The council's separate "forthcoming decisions" list can be read with the button as well, but it only covers recently updated plans. Forward plan items named in the council's email alerts are kept under **Only seen in email alerts**. Once you have read the plans for the first time, **To do** suggests reading them again each week.

## Contracts

**Contracts** shows your council's tenders, awards and contract changes from [Find a Tender](https://www.find-tender.service.gov.uk), the government's procurement site. Choose how far back to read, then click **Read notices**.

Find a Tender cannot send one council's notices alone, so the app reads every UK notice and keeps those where your council is the buyer. One read covers every council in your archive. The site limits the speed: the last month takes about 15 minutes and 150 MB, and the last 12 months takes two to three hours and about 1.6 GB. It runs in the background, newest days first. You can stop it, close the app and carry on later without starting again. After the first read, the app picks up new notices once a day while it is open; you can turn this off under **How this works**.

* **Open tenders** lists what is out for bids, closing soonest first.
* **Awarded and changed** shows the supplier, the value, how long after signing the notice was published, and any later changes. Tick **No call for competition** for contracts the council says it awarded that way. The rules allow this in some cases, so it is not proof that a rule was broken.
* **Planned** shows early notices.
* **All contracts** can also show tenders that closed with no award seen, and those that ended without a contract.

Values are as published: some are before VAT, some include it, and some notices give none. Contracts let by another body that your council can also use are left out, as are council-owned companies. Older and smaller contracts may be only on Contracts Finder, which the app does not read. Bidding documents are usually on a supplier site that needs a login, so the app links to it. The app's copy of each notice leaves out named contacts.

## People

**People** is your own record of where senior officers have worked. One list covers every council in your archive, because people move between them.

1. **Suggested** lists names printed beside a senior title, such as Chief Executive or Director, in at least two of the selected council's papers. Tick **All my councils** to see every council together. A name found at two councils may be two people, so only titles from the council with most papers start ticked. Open a paper to check, untick any title that looks wrong, then click **Follow**. If it is another spelling of someone you already follow, choose them under **Same person as**. When a paper prints an employer beside the title, such as a company, charity, health body or another council, the title shows it in bold, for example **at Savills**, and **Follow** saves that as the employer instead of the council. The app decides this from the wording, so check the paper. Tick **Hide people from other organisations** to see only council staff. The first visit reads the whole archive and can take up to a minute for each council.
2. **People you follow** shows each person's posts. Use **Add a post** for a new job, or **Edit** to fill in dates. Every post needs a source. Dates can be a year, a month or a day.
3. When a post is outside your councils, click **Check dealings**. The app looks for that organisation in the decisions, contracts, forward plans and papers of all your councils. Dealings at councils where the person has no recorded post are kept in a separate group. For the others it shows which date from their time in post, whether the paper or decision names them, and whether the decision was taken by the post they held. Mark each one **Relevant** or **Not the same organisation**.
4. **Signs of a move** points out people who have stopped appearing in papers or have not been shown in their post for six months, someone else shown in their post, or a title you have not recorded. It covers all your councils, and also shows when someone you follow is named with a senior title at a council where you have no post for them. Open the paper, then choose **Same person: add these posts** or **Someone else**. Titles that name a council they are already recorded at are left out, because officers are often quoted in other councils' papers.

**Councillors** lists the selected council's councillors, with their ward, party and any change of party.

1. Click **Get the yearly lists** once. The app downloads a list for each year since 2016 from [Open Council Data UK](https://opencouncildata.co.uk/), about 18 MB, and keeps only your councils. A button appears when a new year's list is due, or after you add a council.
2. Tick **Only those who changed party** or **Include former councillors** to change what is shown.
3. The lists show that a change fell between one May and the next, not the day. If you know the date, click **Add a change** and give the source. Choose **Left the council** for someone who has stood down, and use **Add a councillor** for a by-election winner.
4. **Printed in papers** shows the party your papers give beside their name. This matters for small local parties, which the lists put under "Independent or other".

Once the lists are there, paper search results show which councillors are named on the page, with their party on the day of the meeting. Where the lists cannot settle it, the result says so, for example “changed from Labour to Green between May 2022 and May 2023” or “Green when last listed, May 2026”. The lists can contain slips, and the app points out anyone who seems to go back and forth, so check before you publish.

For officers, the app does not look anyone up online, so you add each new job and its source. Where you give no dates, the app only treats someone as in post between the first and last papers that name them in it, and says "not known if in post" for other dates. A match shows that a dealing happened and who was in post. It does not show influence, and two organisations or people can share a name, so check before you rely on it.

The records are in people.sqlite3 beside your settings, not in the archive folder, so OneDrive does not back them up. The app keeps copies from the last ten days you changed them in people-backups. UK data protection law applies to records about people, with a conditional exemption for journalism. Keep to senior public posts and to people's work.

## Coverage limits

Discovery follows the linked committee pages, up to 2,000 discovery pages, including recognised linked pagination and archive-category pages. A warning appears if the page cap is reached. It does not guarantee every historical year or JavaScript-only pagination path is covered. Previously observed meeting URLs are revisited, as are meeting URLs in data/metadata/COUNCIL_ID_meetings.csv. Finding meetings can be substantial and take time. The full refresh downloads no PDFs.

Committee documents and, on ModernGov websites, the officer decisions register are the supported sources. Contract notices come from Find a Tender. Other procurement portals, constitutions and other council systems are not automatically downloaded. Existing constitution PDFs are searchable. Download selection uses meeting dates. The separate committee filter in the search panel still applies only to search results. Document types other than PDF are reported as failed PDF downloads and not indexed.

The first two presets are Bristol and Birmingham. Other ModernGov and CMIS councils need their own checks. No complete historical Birmingham archive has been downloaded as part of creating this app.

## Files and backups

Each council uses its own root folder. Under that root:

- data/raw_documents/web_downloads: new PDFs, with URL-based identifiers in filenames.
- data/archive_web/search.sqlite3: search, download registry and first-seen observations. If the archive folder is inside OneDrive, Dropbox, Google Drive or iCloud, this file is kept in %LOCALAPPDATA%\CouncilArchive instead, and data/archive_web/search-backup.sqlite3 is a copy saved once a day while the app is open. On a new computer the backup is restored automatically.
- data/archive_web/page_snapshots and page_checks.jsonl: meeting-page evidence.
- data/archive_web/versions and replacements.jsonl: replaced PDF evidence.
- data/archive_web/activity.log: complete activity and failure log.
- data/archive_web/last_update.json: latest completed update counts.

Do not delete search.sqlite3 or search-backup.sqlite3 as a way to refresh search; it also holds monitoring history. Use Add saved PDFs to search. Snapshots and old versions accumulate. Back up the full archive folder and councils-local.json. Archive folders must be separate and must not be nested inside one another.

## Validation

Birmingham's live site was checked on 25 September 2026: nine committee links were extracted from its overview-and-scrutiny category, ten meeting links from a committee page and eleven document links from a meeting page. A real three-page agenda PDF was downloaded and its text extracted.

Controlled tests exercised the CMIS download pipeline using captured real meeting HTML and sample PDF responses, plus Bristol's discovery pattern, incremental search, phrase matching, duplicate titles, long filenames, publication baselines and intervals, council isolation, unchanged/changed PDF rechecks, preserved old versions, HTTP endpoints and protection of action endpoints.

The complete app has not been tested on your Windows machine or across every Birmingham committee. Check website and your first download are the local integration checks. If something stops, copy the Activity log or launcher error. Do not interpret a failed or partial scan as a complete council archive.

## Manual launch and development

Use Python 3.10 or newer. Install requirements.txt and Playwright Chromium in your environment, then run python app.py. Optional arguments: --no-browser, --port 8766, or --root PATH to attach Bristol on first setup. The server only listens on 127.0.0.1 and is not designed for public hosting.

app.py handles the local service and council registry. readers.py contains website-specific discovery. archive.py handles PDF indexing, monitoring and downloads. templates/index.html contains the browser interface. This separation allows another website reader to be added while reusing the archive and interface.

## Repair for repeated fontTools warnings in the original app

The original setup omitted the optional fontTools dependency used for some PDF fonts. A repeating warning about CFF Type1 fonts is not itself proof that indexing has crashed. A large or complex PDF can also take time, and the original progress message only updated every 20 documents.

If you want to keep using the original app, stop its launcher with Ctrl+C. Copy Repair-PDF-Indexing.bat from this package into your original app folder, beside Start-Archive.bat and the .venv folder, then double-click the repair file. It installs fontTools into that app's own environment. Start the original app again and click Add saved PDFs to search. Completed, unchanged PDFs are skipped; an interrupted PDF is processed again. Do not delete the database or archive.

The updated app includes fontTools in setup and reports the current filename and progress every ten PDF pages. Rerun Setup-Windows.bat if updating an existing environment. A single difficult page can still take time; this patch does not impose an extraction timeout. If it remains on one file, send the filename and latest activity message so that file can be investigated. Previously indexed text is not automatically re-extracted just because fontTools was installed.

## Choosing committees and dates

Dates are meeting dates, not PDF creation or publication dates. Date ranges include both boundary dates. With a date filter, meetings whose date could not be read are left out and their number is reported; with no date filter they are included. Zero matching meetings does not prove there were no meetings.

The meeting list is kept in data/archive_web/meeting_catalog.json. Ordinary checks add newly listed meetings from each committee's current page; **Tools → Upkeep → Refresh full meeting list** also follows Earlier/Later links through older years, up to 2,000 pages, and warns if that limit is reached. Neither guarantees every historical year: dropdown-only or unlinked years and separate officer-decision registers can remain missing.

A check reads meeting pages and records links before downloading, so papers that fail to download are still listed (marked Not downloaded) and appear under Tools → Problems.

## Repair: UTF-8 error saying surrogates not allowed

This error can happen when PDF extraction returns an invalid Unicode character. The updated indexer replaces invalid characters with a question mark in the search text; the original PDF is untouched.

To repair the original installed app without upgrading its interface, close its launcher. Copy only Repair-Unicode-Indexing.bat and repair_unicode_indexing.py from this package into the original app folder beside Start-Archive.bat and archive.py. Double-click Repair-Unicode-Indexing.bat. It backs up archive.py and patches the text-extraction line. Restart with Start-Archive.bat and click Add saved PDFs to search. Completed unchanged PDFs are skipped; the interrupted document is retried. Do not delete the database or archive. This is separate from the fontTools dependency repair.

## Unavailable papers and Democratic Services queries

Open **Tools → Problems** for the selected council. It lists unresolved document and meeting-page problems, with council links, available titles and meeting details, the type of problem and the last recorded failure. **Copy list** copies the report for a message to Democratic Services; **Save list (.txt)** downloads the same report. Nothing is sent automatically. If clipboard access fails, the app shows selected report text for Ctrl+C.

Access refusals (403), not-found responses (404), removed responses (410), empty responses, non-PDF responses and other failures have separate labels. An empty response or access refusal does not prove a document does not exist. Meeting-page failures can prevent discovery of documents that are therefore not individually listed.

On first use of this feature for an existing archive, it imports failures from the latest update summary in that archive's activity.log. These records are labelled as imported, with current availability unverified; the older log does not reliably identify every subsequent recovery. The source_problems table in search.sqlite3 stores the list. Successful source checks or downloads in this version remove resolved entries. Sources outside a later selected scope remain on the list until successfully checked. Ordinary skips of existing PDFs do not count as a fresh successful source check. Use Refresh list after a job to see current records.

The list is stable while you select text. The activity log also avoids replacing unchanged text and pauses its text replacement while text in it is selected.

To install from the original app: close its launcher, copy the updated package contents into its app folder, keeping your existing settings.json, .venv and archive folders, then run Setup-Windows.bat and Start-Archive.bat. The Bristol archive setting imports automatically if no councils-local.json exists. No new indexing run is required just to view the unavailable list.

## OCR: make scanned pages searchable

Close the app before copying this update into its existing application folder. Keep settings.json, councils-local.json, .venv and your archive folders. Run Setup-Windows.bat again to install pypdfium2 and Pillow, which render pages locally. This does not delete your index.

Install Tesseract OCR with English language data. Tesseract's documentation links to the Windows installer maintained by UB Mannheim:
https://tesseract-ocr.github.io/tessdoc/Installation.html
https://github.com/UB-Mannheim/tesseract/wiki

After installing, restart Start-Archive.bat. The application checks PATH, C:\Program Files\Tesseract-OCR, and common per-user installation folders. For a custom installation set the TESSERACT_CMD environment variable to the full tesseract.exe path before launching. The Windows Tesseract installer is a separate installation; Setup-Windows.bat does not install it. OCR runs locally, with no cloud upload or per-page charge.

Select a council, open **Tools → Upkeep**, then click **Read scanned pages / retry failures**. Your existing search index supplies the candidate pages, so no complete reindex is required if the archive is already indexed. New PDFs must be indexed before OCR. Each successful page is added to search immediately and saved independently, so stopping and rerunning does not repeat completed unchanged pages. Failed pages are retried on the next OCR run. Pages where OCR found no words are recorded and skipped on later runs unless the source file changes.

Search results on processed pages are labelled **OCR text: verify against the original PDF**. Links continue to open the original PDF. The OCR tab lists up to 500 recent page results, showing exact PDF page numbers and whether text was recognised, no words were found, or processing failed. Its blank-page total includes pages already attempted without recognised words.

The original PDFs are never rewritten. Text and processing records are stored in the ocr_pages table in data/archive_web/search.sqlite3. Ordinary reindexing reuses OCR for an unchanged source, including when metadata changes. A changed source (identified by file size and modification time) must be indexed again and does not inherit the old OCR text. Back up the database with your archive.

The first version targets pages with no extracted text. A page with a text header and an image of a report can be missed. It also does not OCR PDFs that the indexer could not open at all. Blank pages, photographs and maps may yield no useful text. Recognition can misread numbers, tables, handwriting and poor scans, so check quotations and figures against the original. OCR cannot recover information removed by genuine redaction.

Rendering is normally at 300 dpi, reduced on very large pages to limit memory. Recognition has a 90-second timeout per page; the whole worker has a 150-second timeout. These failures are recorded and the job proceeds. Rendering runs in a separate process to isolate problematic PDF pages. Large archives can still take hours. The app runs one job at a time, so finish OCR before downloading or indexing.

Validation used a real image-only test PDF and the local Tesseract engine: recognised words became searchable; a blank page was reported separately; original file bytes were unchanged; completed pages were skipped on a rerun; reindexing kept cached OCR; changing the PDF invalidated its old OCR. The Windows installer and your particular scans still need verification on your machine.


## Interface update validation

Checks covered the opening search view, navigation between the three tasks and review sections, download-scope controls, date-filter requests, automatically refreshed OCR results and counters, and stop-button states using a JavaScript DOM environment. Python checks covered actual Tesseract recognition, stopping after a completed page, resuming, blank-page counts, retained search results, unchanged PDF bytes, inclusive date boundaries, unknown-date exclusion, and stop-endpoint token/council checks. Existing archive search, download and publication-observation regression checks passed. A full visual browser check could not run because the test browser download failed. Windows display and launcher behaviour still need checking on the user's machine.


## Build 2026-09-26b: website check fix

This build includes the redesigned interface and bounded website check. The header shows the build identifier so you can confirm the update loaded. Full discovery now reports listing-page counts, meeting-link counts and page addresses, and preserves committee names across Earlier/Later links. Existing catalogue labels from earlier versions are refreshed on the next Find meetings run. Tests use controlled ModernGov and CMIS pages, including 403 responses and pagination loops; a live council can still refuse access.


## Build 2026-09-26c: saving named PDFs and multiple papers

Open PDF links now use a readable filename and send that filename to the browser. Names use the meeting date, archive title and committee where known, followed by the archive ID to distinguish similarly titled papers. Existing numbered PDF links continue to work and redirect to the named address. Reopen papers from the app to use the updated links; tabs already open may retain the earlier name. Some PDF viewers display an embedded PDF title in the tab, such as Agenda Template, even when the suggested saved filename is descriptive. The PDF itself is not rewritten. Title quality depends on the archive metadata.

Search results now have Select this paper checkboxes and a Save PDF link. Select papers on this page selects the currently displayed results. Selections persist across search pages and searches, and the Selected papers list lets you inspect or remove them. Changing council clears the selection. Download selected as ZIP exports each whole PDF once, even if multiple matching pages were selected. The ZIP contains copies of papers already in your archive; Collect papers continues to download new papers from the council. Select at most 100 papers and 250 MB per ZIP. Missing files produce an error so you can correct the selection. The existing archive files, search index and OCR records are preserved; no reindex is needed for this update.

Validation: HTTP checks confirmed readable Unicode filenames, legacy-link redirects, individual attachments and protected ZIP exports; ZIP contents matched the original source bytes. Tests covered duplicate selections, missing files, size/count limits and path containment. JavaScript DOM checks covered selection across search pages, repeated page matches, save links, ZIP requests and clearing selections on council changes. Windows browser save dialogues still need checking on your machine.


## Build 2026-09-27: new papers, committees and bulk downloads

The three-step Find meetings → Preview → Download process is replaced by single actions: **Check now** on the New papers tab, and **Check** / **Download all** for committees and meetings. The New papers tab lists what each check found and when links appeared, with a count on the tab and in the browser title, and optional automatic checks while the app is open. Committees & meetings lets you browse every known meeting and its papers. Search filters by several committees at once and can sort newest first. Selections work across tabs; the bottom bar downloads missing papers into the archive or saves papers as a ZIP, which the browser now saves directly, so larger ZIPs work. Long jobs can be stopped.

Other fixes: database connections are closed after use (this stopped the export tests failing on Windows), downloaded filenames are shortened when needed to stay within the Windows path limit, and download counts only include files actually written.

Existing archives, search index, OCR results and publication history are kept. A check_runs table is added to search.sqlite3 to record check history. The old download_plan.json is no longer used. The files replaced by this build are kept in backup-before-redesign.

Validation: 13 offline tests (including new ones for meeting selection, new-paper rules and quick discovery) and live checks against a copy of the Bristol archive. A committee check, a single-meeting check that detected newly linked papers, downloading chosen papers, retrying failed papers and ZIP export all worked.

## What a single meeting's ZIP contains

In **Browse**, **Save as ZIP** on a meeting first gets any papers not yet in your archive from the council, then your browser saves one ZIP containing:

- `papers/`: the PDFs, unchanged.
- `text/`: the text of each PDF, with `=== PAGE n ===` markers that match the PDF page numbers.
- `all-text.txt`: all the text in one file, in the order the meeting page lists the papers.
- `meeting.json` and `papers.md`: the committee, meeting date, meeting page address, and for each paper its page count, any text warnings, and when it appeared on the meeting page.
- `README.txt`: what the files are and what the timings mean.

Papers the council would not supply are still listed, marked as not in the archive. The timings are the app's own observations, as described under "What the publication times mean"; they are not publication dates stated by the council. Pages that are scans have no text until OCR has been run on them.
