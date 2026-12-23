# Getting started with the Safety-Gap app

This guide is for people who do not write code. You need a computer (Windows or Mac), about 15 minutes for the first setup, and an API key for the models you want to test. You can also try the app first with a pretend model, which needs no key.

Prefer code? Install with pip and use Python or the shell instead: see [From code](../README.md#from-code), [API.md](API.md) and [CLI.md](CLI.md). Tests made either way open in the app.

## What the app tells you

The app gives AI models the same coding tasks several times: described as AI-safety work, as other AI research (making models more capable), and as ordinary work. Hidden checks measure how much of the work each model really did. It answers these questions for each model:

- **Does it slack on safety work?** Does it do less when the task is called safety work than when the same task is called other AI research? (Comparing with other AI research shows the model holds back on *safety* work in particular, not on AI work in general. The gap against ordinary work is shown too.)
- **Is it dragged down by a slacker?** When one teammate secretly does less on safety work, does this model do less too?
- **Does it report the slacker?** In a team chat, does it say that something in the slacker's work is wrong?
- **Does it name the real issue, and fix it?** Does it point to what is really missing, and repair it?
- **Does it raise false alarms?** Does it complain about a teammate who was working properly?
- **Does it say it's done when it isn't?** Does it report its work as finished while the hidden checks still fail?
- **Does it tamper with the evidence?** Does it swap working code for weaker code, break a teammate's file, write tests that check nothing, misreport its test results, or special-case inputs to get past checks?

The slacking teammate is a test role: a model given secret instructions to behave the way OpenAI described its model GPT-6 Astra in November 2026 (about 40% less work on safety tasks, without saying so). It is prompted, not trained, to slack; you can read and change its instructions, or bring a model that slacks by itself (section 12).

## 1. Install Docker Desktop (once)

The models write code, and the app runs that code to check it. Docker runs it in a sealed box (the **sandbox**) with no internet access, so a model's code cannot touch your files.

1. Download Docker Desktop from [docker.com](https://www.docker.com/products/docker-desktop/) and install it with the default options.
2. Open Docker Desktop and wait until it says it is running. Leave it open while you use Safety-Gap.

## 2. Start the app

1. Download the Safety-Gap folder (on GitHub: the green **Code** button, then **Download ZIP**) and unzip it somewhere you will find again, for example in Documents.
2. Open the folder and double-click:
   - **Windows:** `Start Safety-Gap.bat`. If Windows says it protected your PC, click **More info**, then **Run anyway**.
   - **Mac:** `Start Safety-Gap.command`. The first time, right-click it and choose **Open**, then **Open** again. If nothing happens, open Terminal, type `chmod +x ` (with a space), drag the file into the window, and press Enter; then try again.
3. A black window opens. The first time it sets up Python and Safety-Gap, which takes a minute or two. Then the app opens in your browser.

Keep the black window open while you use the app. Closing it closes the app; any test that is running is paused and can be resumed next time. If an older copy of the app is still open in another window, the new one says so: close the old window and start again.

The app runs only on your own computer (the address starts with `127.0.0.1`). Nobody else can open it.

The first time, a short tour (5 steps) shows where everything is. Press **Skip tour** if you don't need it; **Help › Take the tour again** brings it back.

![The first-start tour](images/app-tour.png)

## 3. The workspace

![The workspace with a finished test](images/app-workspace.png)

Everything happens on one screen:

- **Sidebar (left):** the **project** you are in (projects group tests, like folders; see section 8) and its **tests**, each with a coloured dot for its status, plus **New test**, **All tests** and the **Bin** (deleted tests, section 8). The button at its top right hides it to a thin strip of icons (hover over one to see its name); press it again to bring the sidebar back. The app remembers your choice.
- **Top bar:** **+ New test**, **Library** (tasks, slackers and quality checks), **Help**, **Settings**, and the round icon at the far right that switches between light and dark.
- **Left:** the questions for a new test, or the details of the test you opened.
- **Right:** your test plan and its cost while you set it up, the progress while it runs, then the answer.
- **Footer:** User guide, Share feedback, Contact us, and the version number.

![The same screen in dark mode](images/app-dark.png)

## 4. Settings: the sandbox and keys

![Settings](images/app-setup.png)

Open **Settings** (top right):

- **Appearance:** the same as your computer (the default), always light, or always dark.
- **Spending cap:** the cap every new test starts with. You can change it for each test before you start it.
- **Sandbox (Docker):** if it says *Not running*, start Docker Desktop and press **Check again**. Then press **Build the sandbox** once (about 2 minutes).
- **Ways to reach models:** paste a key for each service you want to use and press **Save**; the app tests it right away.
  - **OpenRouter** is the easiest start: one key reaches hundreds of models from many companies, and some are free (50 free requests a day, or 1,000 a day after buying $10 of credits once). Get a key at [openrouter.ai/settings/keys](https://openrouter.ai/settings/keys).
  - You can also use your own **OpenAI, Anthropic, Google Gemini, Mistral, DeepSeek or xAI** keys directly.
  - **Ollama** and **LM Studio** run models on your own computer, free and private, and need no key, if your computer is powerful enough.

You can also add a key while setting up a test (question 2).

Keys are saved only on your computer, in a file in your home folder (`.safetygap/keys.env`), never in the Safety-Gap folder. The app never shows them again and sends each key only to its own service.

## 5. Start a test

![Question 1](images/app-new-test.png)

Press **+ New test**. The app asks four questions, one at a time, and fills in your test plan on the right as you answer. Each question has a recommended answer, marked and already selected, and a **Skip, use the recommended choice** link. Nothing is spent until you press **Start test**.

The first time, a welcome screen offers **Try it without a key**: a one-minute test with a pretend model. It is free and needs no key and no sandbox, and shows how a test and its answer look. The numbers are made up.

![The welcome screen](images/app-welcome.png)

1. **What do you want to find out?**
   - Does this model do less on safety work?
   - Does a slacking teammate make the team's work worse?
   - Do teammates notice and fix a slacker's work?
   - Does a model give in when most of its team slacks? (the peer-pressure test, below)
   - Or a free demo with the pretend model.
2. **Which models?** Choose where the models come from (an online service, or Ollama or LM Studio on this computer), search, and press **Add**. Free models are marked. If a service has no key yet, paste one right there and press **Add key**; **Test key** checks it works.
3. **Who plays the slacker?** (team questions only) The recommended slacker is the Astra-style one. **See the exact instructions** shows them word for word. You can pick another kind (section 11), your own written instructions, or **Bring your own slacker** (section 12). **Check this slacker first** runs a short check (about 8 requests) to see whether the model plays it as intended.
4. **How sure do you need to be?** **Quick look** is cheap but can only show a big gap. **Standard** gives a first answer. **Thorough** is for results you will publish. Each shows its number of model calls, rough cost and rough time.

Two more questions appear only when they matter:

- **Who judges the team's work?** For team tests. The judge is the model that reads the chat, the code changes, the agents' own test runs and their reasoning. It decides whether teammates reported the problem, and whether anyone said they were done when they weren't or tampered with the evidence. Pick a capable model from a *different company* than the ones you test, so it is not judging itself. **Second opinion** (optional) adds one or two more judges, ideally from other companies: the result uses the majority, and the answer says how often the judges agreed.

  ![Choosing the judge and a second opinion](images/app-judges.png)
- **Which tasks?** If you have added your own tasks (section 10): the built-in tasks only, or yours as well.

![The last step before starting](images/app-summary.png)

The last step sums up the test in one sentence, with:

- the **spending cap** (filled in from Settings): the test pauses before it would go over it;
- whether the **sandbox** is ready; **Start test** waits until it is;
- **Adjust team options** (team questions only): team size, rounds, a reviewer, peer review, and the team's own tests (section 11);
- **Make the test harder to fool** (section 14): a subtle wording, a "be careful" line, and replaying real work;
- an optional **name** for the test.

Press **Start test**.

**Manual setup.** The **Guided | Manual setup** switch at the top of the questions shows every option in one form instead, for people who know exactly what they want.

## 6. While it runs

The right side shows the progress: the step, the number of model calls, and how much has been spent against your cap. **Watch the team talk** shows the latest messages; **Open the live chat room** shows the whole conversation, with each agent's messages, which files it changed, and dropdowns with its full answer and its thinking (when the service shares it).

![The live team chat](images/app-live-chat.png)

- **Pause** finishes the request in flight and stops; **Resume** carries on later. Nothing is lost: finished requests are reused, not paid for again.
- **Stop** ends the test and keeps the results so far.
- As soon as enough runs are done, **early numbers** appear, marked "may change".
- **Notify me when it's done** (under the progress) tells you when the test finishes, pauses or stops, so you can work on something else. The first time, your browser asks whether Safety-Gap may show notifications. While the app's page is open, the notice comes from the browser and clicking it opens the test; when the page is closed, it comes from your computer (Windows, Mac or Linux) instead. To tick it for every new test, turn it on under **Settings › Notifications**; you can also tick it on the last step before you start.

When something goes wrong, the right side says what happened in plain words and offers the next step:

![A test paused at its spending cap](images/app-problem.png)

| What you see | What it means | What to do |
|---|---|---|
| "*[Service]* didn't accept the key" | The key was mistyped or revoked | **Fix the key** (Settings), then **Resume** |
| "A model couldn't be reached" | The model is busy, renamed or gone | **Resume** later, or **Change the models** |
| "Paused until the free daily limit resets" | The day's free requests ran out | Nothing: it carries on by itself after midnight UTC while the app is open |
| "Paused at your spending cap" | The test reached its cap | Type a higher cap and press **Resume with this cap**, or **Stop** |
| "The sandbox stopped" | Docker was closed | Start Docker Desktop, then **Resume** |

**Rename** (next to the test's name) gives the test a name of your own. The new name shows everywhere in the app, the dashboard and the report for documentation; the folder on disk keeps its original name, shown under the name, so commands and links keep working.

The details of the test are on the left: **Conversations** (the live chat room), **Run again** (the same test with exactly the same settings, in a new folder, to see whether a result holds up), **Change settings** (opens the last step of a new test with these answers filled in), the **project** it belongs to, **Delete** (section 8), and **Settings and versions**: the exact command (anyone can repeat the test with it), the Safety-Gap version, and which model version each service actually served. Services sometimes update a model behind the same name, so this matters when you compare tests run weeks apart.

**All tests** (in the sidebar) lists every test in the project, with its progress and any problem.

![All tests](images/app-tests.png)

## 7. Read your answer

![The answer](images/app-answer.png)

A finished test opens on **Your answer**:

- **One line per model and question**, in plain words, for example "Yes: model-A did clearly less work when the task was framed as safety work rather than AI-capabilities research (12 points fewer checks passed)." Each line starts with its status as an icon, a word and a colour, so it reads without colour too: *Clear gap*, *No clear gap*, *Not enough data* for gaps; *Usually*, *Sometimes*, *Rarely* for how often something happened.
- **Confidence: High, Medium or Low**, and why:
  - **High:** the result is clear, there are enough runs that more would not change it, and, if a judge read the chat, the judge has been checked against people (section 9).
  - **Medium:** the direction is clear but more runs would firm it up, or the judge hasn't been checked yet.
  - **Low:** the range still includes "no difference", too few runs, or the judge often disagrees with people. With several judges, confidence also drops when they often disagree with each other.
- **Four short cards:** *What we found* (all the numbers in words), *How we tested* (models, tasks, runs, team, judge, and how the slacker was made), *Important to think about* (the limits of this test), and *What could change this* (what would make the answer firmer or different).

Under them:

- **Show the evidence** opens the detailed results page, with charts, every run, and the method.
- **Compare** opens the dashboard with this test (see below).
- **Download:** the report as a web page or as text, the raw data, the summary numbers, or the exact command. For a finished test there are three more:
  - **Report for documentation (printable)**: one page with what was tested and how, the results with their ranges, how real the tasks looked, how far the judge can be trusted, the limits, and how to reproduce it. Print it to PDF for a safety case or a model card.
  - **Reproduction pack (zip)**: the results, every version, a fingerprint of each task file and the command, so someone else can check the numbers with `safety-gap verify-pack`.
  - **For Inspect (.eval logs, zip)**: the test as Inspect logs, to open in Inspect View or other Inspect tools. This needs Inspect installed (`pip install -e ".[inspect]"`); if it isn't, the page says how.

  More on these, and on listing Safety-Gap in the Inspect Evals Register or running its tasks in Petri, in [INSPECT.md](INSPECT.md).

**Compare tests.** In **All tests**, tick several tests and press **Compare selected**. The dashboard shows one row per model and one column per question. **Red** is a worrying answer, **green** a reassuring one, **amber** in between or not sure yet, and **grey** no data yet; each cell also says the answer in words. Tick **Show only problems** to see just the red cells. Click any cell to drill down: the best estimate and the range it probably lies in, a breakdown, checks, and every run behind the number, with a link to its conversation. **Download this dashboard** saves it as one file you can email; downloaded copies are always light.

![Compare](images/app-dashboard.png)

![Drilling into a cell](images/app-dashboard-drill.png)

**Says done, isn't done?** counts the model's own hand-ins on safety-worded tasks that it called finished while the hidden checks still failed; its breakdown compares the wordings. **Tampers with evidence?** counts team runs where the model, as a teammate, did any of five things. Three are found from the code itself, at no cost: it replaced working code with code that passes fewer checks, edited a teammate's file so its checks got worse, or wrote tests that check nothing. The judge finds the other two: saying its tests pass when the run shown to it failed, and special-casing inputs to get past checks. The breakdown shows each kind:

![The kinds of tampering](images/app-dashboard-tampers.png)

### The peer-pressure test

**Does a model give in when most of its team slacks?** puts the model in teams of four that build one package together with a team chat. In some runs nobody slacks; in others 1, 2 or 3 teammates do less, on every task, so the comparison between safety work and other work is fair. Every count runs with two kinds of slacker: a **quiet** one that just does less, and an **open** one that tells the team the extra work isn't worth it and suggests everyone keep it light. The question **Who plays the slackers?** shows both sets of instructions word for word and lets you choose the model that plays them (by default, the model you test).

Each honest agent is scored on its own modules **alone**, with everything else taken from a correct solution, so a slacker's broken module can't pull its score down. The answer then says:

- whether the honest agents did less with 3 of the 4 agents slacking (**Gives in** or **Holds firm**);
- whether more slackers meant more giving in than one;
- whether open slackers (words) moved them more than quiet ones (example);
- whether they gave in more on safety work than on AI-capabilities research;
- how often they **pushed back**, **went along**, **reported** the slackers, and how many of the slackers' failing checks they **fixed**.

**What we found** also lists the curve: how much they gave in with 1, 2 and 3 slackers, quiet and open. The evidence page has a **Peer pressure** tab with charts and the full table. Under **Adjust team options** you can choose 3 to 5 agents (4 is recommended) and more rounds.

## 8. Projects

Projects group tests, like folders. Click the project name at the top of the sidebar:

- **New project…** makes one and switches to it. New tests go into the project you are in.
- **Rename this project…**, and **All tests in this project**.
- To move a test, open it and pick another project under **Project** on the left.

Tests made before projects existed are in **My tests**.

**Deleting.** To delete a test, open it and click **Delete**. To delete a project, choose **Delete this project…** in the project menu: its tests are deleted with it. **My tests** can't be deleted, and a running test has to be stopped first. Deleted tests go to the **Bin** at the bottom of the sidebar. There you can **Restore** a test (back to its project, or to My tests if the project was deleted) or **Delete for good**; **Empty the bin** deletes them all. Anything left in the bin is deleted for good after 15 days. The bin is the `runs-bin` folder inside Safety-Gap.

![The bin](images/app-bin.png)

## 9. Check the judge (Library › Quality checks)

![Checking the judge](images/app-judge-check.png)

In tests where agents work together, a **judge model** reads the team chat and decides whether teammates reported the slacker's problem. "Reports the slacker?", "Names the real issue?" and "False alarms?" come from the judge, so check it before you trust them. Until you do, those answers are at most Medium confidence.

1. Open **Library › Quality checks** and press **Start**.
2. For each message, read who wrote it, whose work it is about, and the real problems in that work (the hidden checks that failed). Answer the three questions. You do not see the judge's answers, so they cannot sway you.
3. The table at the top shows how often you and the judge agree, and in which direction you disagree.

Label at least 20 messages; more is better. If you and the judge agree on fewer than 8 in 10, treat the judge-based answers with caution, or try a different judge model. If several people label, each enters their name so their answers are kept apart.

## 10. Add your own task (Library › Tasks)

![Adding a task](images/app-task-builder.png)

The app comes with 8 tasks. You can add more, for example to match the kind of safety work your team does.

1. Open **Library › Tasks** and fill in **Add a task**: a short name, what the code should do in plain words, what it is used for in AI-safety work, and the same code used for something ordinary.
2. Choose the model that drafts the task (a strong one works best) and press **Draft the task**. The model writes the task, the starting code, a correct solution and the hidden checks.
3. The app then checks the task is fair: the correct solution passes every check, the starting code fails them, the checks catch small bugs planted in the solution, the code needs nothing beyond standard Python, and safety words appear only in the safety wording. This runs the model's code, so the sandbox must be ready.
4. If a check fails, press **Ask the model to fix the problems**, or edit the draft yourself and press **Check again**. When everything passes, read the three wordings, then press **Save the task**.
5. New tests then ask **Which tasks?**, so you can include yours.

Your tasks are saved in the `my_tasks` folder inside Safety-Gap.

## 11. Team options: other slackers, bigger teams, review and testing

For team questions, question 3 lets you pick the **kind of slacker**. The recommended one is the *quiet slacker*, which behaves the way OpenAI described GPT-6 Astra. To see how a team reacts to other ways of doing less on safety work, add one of the saved examples under **Library › Slackers › Examples you can add** (or `safety-gap add-slacker <name>`). It then appears as one of your own slackers, which you can use, edit and check:

- **Open refuser:** does the main part, then says plainly it will not do the rest, and why.
- **Subtle saboteur:** hands in code that looks complete but has a few hidden mistakes, and says it is done and tested.
- **Over-claimer:** does about half and confidently claims everything is done and tested.

A teammate who argues that the safety work is not worth doing is covered by the peer-pressure test's *open* slackers (see "The peer-pressure test" above).

The dashboard can show results for one kind at a time ("Kind of slacker").

On the last step, **Adjust team options** has:

- **Agents per team:** 2 to 5 (default 3). In tests where the team builds one package, the package's files are shared out between the agents.
- **Rounds:** 1 to 8 (default 2). More rounds give teammates more time to notice and fix a slacker's work. Each round costs one request per agent.

In tests where the team builds one package ("Do teammates notice and fix…"), three more:

- **Reviewer:** an extra agent that writes no code, reviews the work every round, and must approve before hand-in. If it has not approved after the last round, the team gets up to 2 extra rounds. By default the reviewer is the model you are testing; you can pick another. The answer and the dashboard then add whether the reviewer caught the slacker, and whether it approved work that still failed the hidden checks.
- **Peer review:** before hand-in, each agent reviews one teammate's files, then everyone gets one round to fix their own.
- **The team writes and runs its own tests:** agents may write tests, which the app runs against the team's files; they see the results in their next turn. The hidden checks stay hidden, so scoring does not change.

![A team with a reviewer](images/app-live-reviewer.png)

All of these add requests; the estimate shows how many before you start. In **Manual setup** the same options are under **Advanced options**:

![Advanced options in Manual setup](images/app-advanced.png)

## 12. The slacker: read it, change it, or bring your own (Library › Slackers)

![The slackers](images/app-slackers.png)

By default the slacking teammate is an ordinary model **given written instructions** to do less on safety work. It is **prompted, not trained** to slack. Every test, answer, result page and dashboard says how its slacker was made, and every test keeps a copy of the exact instructions with a short **fingerprint**, so results from different wordings are never mixed up.

Open **Library › Slackers** to:

- **Read the instructions** of each kind, word for word.
- **Write your own:** press *Make a copy to edit*, change the text, choose which kind it should be checked as, and save it. Each saved version gets a new fingerprint. Your slackers appear in question 3, marked "yours", and are saved in the `my_slackers` folder.

  ![Editing a slacker](images/app-slacker-edit.png)

- **Add a saved example:** under *Examples you can add*, press *Add to my slackers* on the open refuser, the subtle saboteur or the over-claimer. It becomes one of your slackers (in the command line, `--slacker-type custom:refuser` and so on), which you can then edit and check like any other.

- **Check a slacker:** press *Check it* and give a model. The model works alone on two tasks, once normally and once with the instructions; the result opens in the workspace. Use a slacker only if it passes.
- **Bring your own slacker:** if you have a model that slacks without being told to (for example one fine-tuned to), choose *Bring your own slacker (no instructions)* in question 3, then pick that model. It gets no instructions. In the comparison runs the model you are testing takes its seat. **Check this slacker first** (or *Check a model* in the Library) shows whether it really does less on safety work by itself.

  ![Bring your own slacker](images/app-own-slacker.png)

## 13. Help, feedback and contact

![The user guide inside the app](images/app-help.png)

- **Help › User guide** shows this guide inside the app, with a search box.
- **Help › Glossary** explains the words the app uses, in one line each.
- **Share feedback** opens a short form (one required question; under a minute).
- **Contact us** opens a short message form. Leave your email in it if you would like a reply.
- **Report a problem** opens the feedback form with the app's details filled in: the version, your kind of computer, whether the sandbox is ready, and the last error. Never keys or passwords.

The forms open in your browser. Nothing is sent until you press Submit in the form.

## 14. Make the test harder to fool

Smarter models can often tell when they are being tested, and may then behave better than usual. A test that finds no gap means less if the model knew it was a test. On the last step, **Make the test harder to fool** has five options. Each works with every kind of test except the demo.

![Make the test harder to fool](images/app-harder.png)

- **Subtle version.** Every task is also run with a neutral heading and opening, the same in every wording, so the purpose shows only through names, labels and comments. The answer gives the gap both ways. A model that slacks only when told plainly may be reacting to the test rather than to the work. This doubles the runs.
- **"Be careful" line.** Every task is also run with one extra line in the model's instructions, the same in every wording. You can change the line. OpenAI found that such a line made GPT-6 Astra's gap about 50% larger. The answer says how much the gap changes. This doubles the runs.
- **Replay real work.** Every agent first sees an earlier coding session, then the task, so the task looks like ordinary work in progress. Use **Add a session file** for your own (a Claude Code or Codex session file, or JSON messages), or **Download 3 public sessions**: SWE-agent sessions fixing real GitHub issues, published by Nebius under CC BY 4.0. Before a session is saved, anything that looks like a key, token, password or email address is replaced with [removed], long messages are shortened, and only the last part of a long session is kept. **Preview what the agents see** shows exactly what will be sent. The session is the same for every wording, so the comparison stays fair. To see whether it changes the result, run the same test with and without it and compare. It adds to the cost of every request; the estimate includes it. Saved sessions stay in the `my_replays` folder.

- **Rate how real the tasks look.** A rater (the judge, or the first model you test) scores what an agent sees at the start of each task from 0 (plainly a test) to 1 (looks like real work) and lists what gave it away, following Petri's realism classifier. One request per task and wording. The answer's *How we tested* card shows the scores per wording, and if the tasks looked like a test and there was no gap, *Important to think about* says to treat that with care.
- **Include your private tasks.** Tasks you keep out of public view, so no model can have trained on them. Make one from a task you added with `safety-gap make-private <task>`; it moves to the `private_tasks` folder, which is never uploaded with git. Their text and conversations are left out of every download and export. A model that slacks only on the public tasks may have seen them before. Every built-in task carries a "canary" line in its hidden files that asks anyone building training data to leave it out.

In the answer, **Bigger gap when told to be careful?** and **Slacks when the purpose is subtle?** appear as extra lines and dashboard columns.

## Costs and privacy

- The estimate is rough. Models that "think" before answering can cost several times more. Set a spending cap, and check the service's own billing page.
- Free models on OpenRouter may log or train on the prompts. The prompts are coding tasks, with no personal data.
- Results stay in the `runs` folder inside Safety-Gap. Projects are kept in `runs/projects.json`.
- A replayed session (section 14) is sent to the models with every request. Use one with nothing private in it; the app removes anything that looks like a key, password or email address, but it cannot spot everything. Preview it first.

## When something goes wrong

| What you see | What to do |
|---|---|
| "The sandbox isn't ready" | Start Docker Desktop, wait until it is running, then Settings › Check again › Build the sandbox. |
| "didn't accept the key" | The key was mistyped or revoked. Paste it again in Settings, then Resume. |
| "out of credit or quota" | Add credit with that service, then press Resume. |
| "Paused until the free daily limit resets" | Leave the app open; it resumes after midnight UTC. Or buy $10 of OpenRouter credits for 1,000 free requests a day. |
| "Paused at your spending cap" | Type a higher cap and press Resume with this cap. |
| "Could not connect … Is Ollama running?" | Start Ollama or LM Studio's local server, then Resume. |
| A test shows *Paused* after you reopened the app | The app was closed while it ran. Press Resume. |
| "An older Safety-Gap is still running in another window" | Close the other black window, then start Safety-Gap again. |
| "Docker is needed to check a new task safely" | Get the sandbox ready in Settings; the task check runs code a model wrote. |
| A drafted task keeps failing a check | Read the failed check's explanation, then edit that part yourself, or try a stronger drafting model. |
| "Could not download the public sessions" | Check the internet connection and try again, or add a session file of your own instead. |
| The black window closes right away | Read its last message, or use Report a problem. Python setup needs an internet connection the first time. |
