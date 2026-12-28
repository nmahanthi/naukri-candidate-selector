/* Client-side JD Parser, Naukri Normalizers, CV Extractor, and Full-CV Hybrid Scorer */
(function (global) {
  "use strict";

  const SKILL_ALIASES = {
    py: "python", python3: "python", js: "javascript", ts: "typescript",
    reactjs: "react", "react.js": "react", nextjs: "next.js",
    nodejs: "node.js", "node.js": "node.js", node: "node.js",
    postgres: "postgresql", psql: "postgresql", mongo: "mongodb",
    k8s: "kubernetes", "amazon web services": "aws", gcp: "google cloud",
    "google cloud platform": "google cloud", "ms azure": "azure", "microsoft azure": "azure",
    "ci cd": "ci/cd", cicd: "ci/cd", "rest api": "rest apis", "restful apis": "rest apis",
    ml: "machine learning", dl: "deep learning", genai: "generative ai",
    llms: "llm", nlp: "natural language processing",
    o365: "microsoft 365", m365: "microsoft 365", "office 365": "microsoft 365",
    "microsoft 365 administration": "microsoft 365", "office 365 administration": "microsoft 365",
    "ms teams": "microsoft teams", teams: "microsoft teams",
    sharepoint: "sharepoint online", "onedrive for business": "onedrive",
    "azure ad": "entra id", "azure active directory": "entra id", entra: "entra id",
    "entra portal": "entra id", "microsoft entra id": "entra id",
    "azure ad connect": "azure ad connect", "entra connect": "azure ad connect",
    "microsoft entra connect": "azure ad connect",
    purview: "microsoft purview", "defender for o365": "defender for office 365",
    "microsoft defender for office 365": "defender for office 365",
    eac: "exchange admin center", "root-cause analysis": "root cause analysis", rca: "root cause analysis",
    "data loss prevention": "dlp", "zero trust security": "zero trust", az900: "az-900",
    "powershell scripting": "powershell", "powershell ise": "powershell",
    qmmad: "quest migration manager", odm: "quest odm", odmt: "quest odm",
    "quest on demand migration": "quest odm",
    "tenant-to-tenant migrations": "tenant-to-tenant migration", "tenant migration": "tenant-to-tenant migration",
    "microsoft 365 migrations": "m365 migration", "m365 migrations": "m365 migration",
    "exchange migrations": "exchange migration", "exchange online migration": "exchange migration",
    gpo: "group policy", "active directory domain services": "active directory", "ad ds": "active directory",
  };

  const KNOWN_SKILLS = [
    "python", "java", "javascript", "typescript", "go", "c++", "c#", ".net", ".net core", "sql",
    "fastapi", "django", "flask", "spring boot", "node.js", "express", "react", "next.js", "angular",
    "tailwind css", "postgresql", "mysql", "mongodb", "redis", "elasticsearch", "snowflake",
    "aws", "azure", "google cloud", "docker", "kubernetes", "terraform", "github actions", "ci/cd",
    "rest apis", "graphql", "microservices", "kafka", "pyspark", "airflow",
    "machine learning", "deep learning", "natural language processing", "generative ai", "llm", "rag",
    "langchain", "pytorch", "scikit-learn", "pandas", "numpy", "power bi", "tableau", "excel",
    "git", "jira", "playwright", "selenium", "pytest", "automation testing", "system design",
    "microsoft 365", "exchange online", "exchange hybrid", "exchange on-premises", "exchange admin center",
    "microsoft 365 admin center", "outlook", "mail flow", "microsoft teams", "sharepoint online",
    "entra id", "active directory", "conditional access", "intune", "microsoft purview",
    "defender for office 365", "dlp", "information protection", "ediscovery", "litigation hold",
    "retention labels", "sensitivity labels", "spf", "dkim", "dmarc", "zero trust", "powershell", "kql",
    "viva", "viva glint", "viva insights", "az-900", "sla management", "root cause analysis", "itil",
    "quest migration manager", "quest odm", "admt", "sharegate", "avepoint", "cloudiway",
    "tenant-to-tenant migration", "hybrid migration", "exchange migration", "m365 migration",
    "on-premises to exchange online migration", "onedrive", "onedrive migration", "teams migration",
    "sharepoint migration", "mailbox migration", "mailbox data recovery", "recipient management",
    "mailbox provisioning", "azure ad connect", "cross-forest migration", "domain consolidation",
    "windows server", "group policy", "dns", "dhcp", "kerberos", "ldap", "servicenow",
  ];

  const ALL_SURFACE_TERMS = Array.from(new Set([...KNOWN_SKILLS, ...Object.keys(SKILL_ALIASES)])).sort(
    (a, b) => b.length - a.length
  );

  const INDIAN_CITIES = [
    "bengaluru", "bangalore", "hyderabad", "pune", "mumbai", "navi mumbai", "thane",
    "chennai", "delhi", "new delhi", "ncr", "gurgaon", "gurugram", "noida",
    "kolkata", "ahmedabad", "kochi", "cochin", "jaipur", "indore", "chandigarh", "coimbatore",
  ];

  const CITY_ALIASES = {
    bangalore: "bengaluru",
    gurugram: "gurgaon",
    cochin: "kochi",
    "new delhi": "delhi",
    "work from home": "remote",
    wfh: "remote",
  };

  const STOPWORDS = new Set([
    "a", "an", "the", "and", "or", "in", "on", "of", "for", "to", "with", "by", "as",
    "at", "from", "is", "are", "be", "this", "that", "will", "should", "must", "have",
    "has", "good", "strong", "experience", "years", "year", "yrs", "role", "job", "work",
    "team", "using", "skills", "knowledge", "required", "preferred", "nice", "candidate",
  ]);

  function escapeRegex(s) {
    return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  function normalizeSkill(raw) {
    const cleaned = String(raw || "").trim().toLowerCase().replace(/\s+/g, " ").replace(/^[.,;:/()[\]]+|[.,;:/()[\]]+$/g, "");
    if (!cleaned) return "";
    return SKILL_ALIASES[cleaned] || cleaned;
  }

  function deduplicateSkills(list) {
    const seen = new Set();
    const out = [];
    for (const raw of list || []) {
      const norm = normalizeSkill(raw);
      if (norm && !seen.has(norm)) {
        seen.add(norm);
        out.push(norm);
      }
    }
    return out;
  }

  function extractSkillsFromText(text) {
    if (!text) return [];
    const lower = text.toLowerCase();
    const found = [];
    const seen = new Set();
    for (const term of ALL_SURFACE_TERMS) {
      const pat = new RegExp(`(?<![a-z0-9_])${escapeRegex(term)}(?![a-z0-9_])`);
      if (pat.test(lower)) {
        const canon = normalizeSkill(term);
        if (canon && !seen.has(canon)) {
          seen.add(canon);
          found.push(canon);
        }
      }
    }
    return found;
  }

  function normalizeLocation(loc) {
    const c = String(loc || "").trim().toLowerCase().replace(/\s+/g, " ").replace(/[.,;]+$/g, "");
    return CITY_ALIASES[c] || c;
  }

  function titleCase(str) {
    return String(str || "").replace(/\b\w/g, (ch) => ch.toUpperCase());
  }

  function parseExperienceYears(val) {
    if (val === null || val === undefined || val === "") return null;
    if (typeof val === "number" && !Number.isNaN(val)) return Math.round(val * 100) / 100;
    const text = String(val).trim().toLowerCase();
    if (!text || ["-", "na", "n/a", "none"].includes(text)) return null;
    if (text.includes("fresher")) return 0;
    const ym = text.match(/(\d+(?:\.\d+)?)\s*(?:years?|yrs?|y)\b/);
    const mm = text.match(/(\d+(?:\.\d+)?)\s*(?:months?|mos?|m)\b/);
    if (ym || mm) {
      const y = ym ? parseFloat(ym[1]) : 0;
      const m = mm ? parseFloat(mm[1]) : 0;
      return Math.round((y + m / 12) * 100) / 100;
    }
    const nm = text.match(/(\d+(?:\.\d+)?)/);
    return nm ? Math.round(parseFloat(nm[1]) * 100) / 100 : null;
  }

  function parseCtcLpa(val) {
    if (val === null || val === undefined || val === "") return null;
    if (typeof val === "number" && !Number.isNaN(val)) return val > 500 ? Math.round((val / 100000) * 100) / 100 : val;
    const text = String(val).trim().toLowerCase().replace(/,/g, "");
    if (!text || ["-", "na", "n/a", "none", "not disclosed"].includes(text)) return null;
    const lm = text.match(/(\d+(?:\.\d+)?)\s*(?:lpa|lakhs?|lacs?|l\b)/);
    if (lm) return Math.round(parseFloat(lm[1]) * 100) / 100;
    const nm = text.match(/(\d+(?:\.\d+)?)/);
    if (!nm) return null;
    const num = parseFloat(nm[1]);
    return num > 10000 ? Math.round((num / 100000) * 100) / 100 : Math.round(num * 100) / 100;
  }

  function parseNoticeDays(val) {
    if (val === null || val === undefined || val === "") return null;
    if (typeof val === "number" && !Number.isNaN(val)) return Math.max(0, Math.round(val));
    const text = String(val).trim().toLowerCase();
    if (!text || ["-", "na", "n/a", "none"].includes(text)) return null;
    if (text.includes("immediate") || text.includes("available now") || /\b0\s*days?\b/.test(text)) return 0;
    if (text.includes("serving") && !/\d/.test(text)) return 15;
    const mm = text.match(/(\d+(?:\.\d+)?)\s*(?:months?|mos?|m\b)/);
    if (mm) return Math.round(parseFloat(mm[1]) * 30);
    const wm = text.match(/(\d+(?:\.\d+)?)\s*(?:weeks?|wks?)/);
    if (wm) return Math.round(parseFloat(wm[1]) * 7);
    const dm = text.match(/(\d+)\s*(?:days?|d\b)/);
    if (dm) return parseInt(dm[1], 10);
    const nm = text.match(/(\d+)/);
    if (nm) {
      const n = parseInt(nm[1], 10);
      return n <= 3 ? n * 30 : n;
    }
    return null;
  }

  function extractAllLocations(text) {
    const lower = String(text || "").toLowerCase();
    const hits = [];
    const seen = new Set();
    for (const city of INDIAN_CITIES) {
      const m = lower.match(new RegExp(`\\b${escapeRegex(city)}\\b`));
      if (m) {
        const canon = titleCase(normalizeLocation(city));
        if (!seen.has(canon)) {
          seen.add(canon);
          hits.push({ city: canon, pos: m.index });
        }
      }
    }
    hits.sort((a, b) => a.pos - b.pos);
    return hits.map((h) => h.city);
  }

  function extractJdResponsibilities(rawJd, title) {
    const items = [];
    const seen = new Set();
    const titleLow = String(title || "").trim().toLowerCase();
    const skipPrefixes = [
      "job title:", "role:", "position:", "title:", "location:", "experience:",
      "ctc:", "salary:", "budget:", "notice period:", "key responsibilities",
      "responsibilities", "required skills", "requirements", "must have",
      "good to have", "nice to have", "preferred", "role purpose", "candidate profile", "qualifications",
    ];
    const lines = String(rawJd || "").split(/\r?\n/);
    for (let idx = 0; idx < lines.length; idx++) {
      const rawLine = lines[idx];
      const cleaned = rawLine.replace(/^[\s•\-*\x7f\u2022\d.)]+/, "").trim();
      if (cleaned.length < 12) continue;
      const low = cleaned.toLowerCase().replace(/:+$/, "");
      if (titleLow && low === titleLow) continue;
      if (idx === 0 && cleaned.split(/\s+/).length <= 5 && !/^[\s•\-*\x7f]/.test(rawLine)) continue;
      if (skipPrefixes.some((p) => low === p || (low.startsWith(p + " ") && low.length <= p.length + 2))) continue;
      if (/^(?:role|location|experience|ctc|salary|budget|notice\s*period)\s*[:\-]/.test(low)) continue;
      if (cleaned.split(/\s+/).length < 3) continue;
      if (!seen.has(low)) {
        seen.add(low);
        items.push(cleaned);
      }
      if (items.length >= 18) break;
    }
    return items;
  }

  function parseJobDescription(rawJd, explicitTitle) {
    const lines = String(rawJd || "").split(/\r?\n/);
    const reqLines = [];
    const prefLines = [];
    let mode = "req";
    for (const line of lines) {
      const low = line.trim().toLowerCase();
      if (/^(?:nice\s*to\s*have|good\s*to\s*have|preferred|bonus|plus|optional)\b/.test(low)) {
        mode = "pref";
        continue;
      }
      if (/^(?:must\s*have|required|mandatory|responsibilities|qualifications|skills)\b/.test(low)) {
        mode = "req";
      }
      if (mode === "pref") prefLines.push(line);
      else reqLines.push(line);
    }

    let reqSkills = extractSkillsFromText(reqLines.join("\n"));
    let prefSkills = extractSkillsFromText(prefLines.join("\n")).filter((s) => !reqSkills.includes(s));
    if (!prefLines.join("").trim() && reqSkills.length > 7) {
      prefSkills = reqSkills.slice(7);
      reqSkills = reqSkills.slice(0, 7);
    }

    // Title
    let title = (explicitTitle || "").trim();
    if (!title) {
      const nonEmpty = lines.map((l) => l.replace(/^[#*\-\s\x7f]+/, "").trim()).filter(Boolean);
      for (const ln of nonEmpty.slice(0, 5)) {
        const tm = ln.match(/^(?:job\s*title|role|position|title)\s*[:\-]\s*(.+)$/i);
        if (tm) { title = tm[1].trim().slice(0, 100); break; }
      }
      if (!title && nonEmpty.length) {
        const first = nonEmpty[0];
        if (
          nonEmpty.length >= 2 &&
          /\b(?:systems|technologies|tech|pvt|ltd|inc|solutions|consulting|services|corp)\b/i.test(first) &&
          nonEmpty[1].length <= 90 &&
          !/^(?:experience|location|role\s+purpose|about)\b/i.test(nonEmpty[1])
        ) {
          title = nonEmpty[1];
        } else if (first.length <= 90) {
          title = first;
        } else {
          title = "Untitled Role";
        }
      }
    }

    // Experience range
    let minExp = 0, maxExp = 15;
    const rangeM = rawJd.match(/(\d+(?:\.\d+)?)\s*(?:-|to|–)\s*(\d+(?:\.\d+)?)\s*(?:years?|yrs?)/i);
    if (rangeM) {
      minExp = Math.min(parseFloat(rangeM[1]), parseFloat(rangeM[2]));
      maxExp = Math.max(parseFloat(rangeM[1]), parseFloat(rangeM[2]));
    } else {
      const minM = rawJd.match(/(?:minimum|min\.?|at\s*least)?\s*(\d+(?:\.\d+)?)\s*\+\s*(?:years?|yrs?)|(?:minimum|min\.?|at\s*least)\s*(\d+(?:\.\d+)?)\s*(?:years?|yrs?)/i);
      if (minM) {
        minExp = parseFloat(minM[1] || minM[2]);
        maxExp = Math.round((minExp + 4) * 10) / 10;
      }
    }

    const remoteAllowed = /\b(?:remote|work\s+from\s+home|wfh|hybrid)\b/i.test(rawJd);
    const locations = extractAllLocations(rawJd);
    const noticeM = rawJd.match(/(?:notice\s*period|joining\s*time|availability)\s*[:\-]?\s*(?:up\s*to|max\.?|within|immediate\s*to)?\s*(immediate|\d+\s*(?:days?|months?|mos?|weeks?))/i);
    const maxNotice = noticeM ? parseNoticeDays(noticeM[1]) : (/\bimmediate\s*joiner\b/i.test(rawJd) ? 15 : null);

    let maxCtc = null;
    const ctcRangeM = rawJd.match(/(?:ctc|salary|budget|compensation|package)\s*[:\-]?\s*(?:inr|rs\.?|₹)?\s*\d+(?:\.\d+)?\s*(?:-|to|–)\s*(\d+(?:\.\d+)?)\s*(?:lpa|lakhs?|lacs?)/i);
    if (ctcRangeM) maxCtc = parseFloat(ctcRangeM[1]);
    else {
      const ctcSingleM = rawJd.match(/(?:up\s*to|max\.?|budget|ctc|salary|package)\s*[:\-]?\s*(?:up\s*to\s*)?(?:inr|rs\.?|₹)?\s*(\d+(?:\.\d+)?\s*(?:lpa|lakhs?|lacs?))/i);
      if (ctcSingleM) maxCtc = parseCtcLpa(ctcSingleM[1]);
    }

    return {
      id: null,
      title: title || "Untitled Role",
      raw_jd: rawJd.trim(),
      must_have_skills: deduplicateSkills(reqSkills),
      nice_to_have_skills: deduplicateSkills(prefSkills),
      responsibilities: extractJdResponsibilities(rawJd, title),
      min_experience_years: minExp,
      max_experience_years: maxExp,
      preferred_locations: locations,
      remote_allowed: remoteAllowed,
      max_notice_days: maxNotice,
      max_ctc_lpa: maxCtc,
      select_threshold: 70,
      consider_threshold: 48,
      weights: {
        must_have_skills: 0.35, nice_to_have_skills: 0.10, responsibility_alignment: 0.15,
        experience: 0.15, semantic_relevance: 0.15, location: 0.04, notice_period: 0.03, ctc_fit: 0.03,
      },
    };
  }

  function parseResumeText(text, filename) {
    const cleanText = String(text || "").trim();
    const lines = cleanText.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
    let name = "";
    for (const ln of lines.slice(0, 8)) {
      const stripped = ln.replace(/[^a-zA-Z\s.]/g, "").trim();
      const words = stripped.split(/\s+/).filter(Boolean);
      if (words.length >= 1 && words.length <= 4 && !/(resume|curriculum|vitae|cv|profile|summary|email|phone)/i.test(stripped)) {
        name = titleCase(stripped.toLowerCase());
        break;
      }
    }
    if (!name) name = titleCase((filename || "Candidate").replace(/\.[^.]+$/, "").replace(/[_\-]+/g, " "));

    const emailM = cleanText.match(/[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+/);
    const phoneM = cleanText.match(/(?:\+91[\s\-]?)?[6-9]\d{4}[\s\-]?\d{5}/);

    let exp = null;
    for (const pat of [
      /(?:total\s+experience|experience|exp)\s*[:\-]\s*(\d+(?:\.\d+)?\s*\+?\s*(?:years?|yrs?)(?:\s*\d+\s*(?:months?|mos?))?)/i,
      /(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:[a-zA-Z0-9,&/\-\s]{0,70}?\s+)?experience/i,
      /(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\s+in\b/i,
    ]) {
      const m = cleanText.match(pat);
      if (m) { exp = parseExperienceYears(m[1]); if (exp !== null) break; }
    }
    if (exp === null) {
      const expSec = cleanText.match(/(?:professional\s+experience|work\s+experience|experience)\b([\s\S]*?)(?:\n(?:education|certifications)\b|$)/i);
      if (expSec) {
        const yrs = (expSec[1].match(/\b(19\d{2}|20\d{2})\b/g) || []).map(Number);
        if (yrs.length) {
          const maxYr = /\b(?:present|current|till\s+date)\b/i.test(expSec[1]) ? new Date().getFullYear() : Math.max(...yrs);
          const span = Math.max(0, Math.min(maxYr - Math.min(...yrs), 40));
          if (span > 0) exp = span;
        }
      }
    }

    const currCtcM = cleanText.match(/(?:current\s*(?:ctc|salary)|ctc|salary)\s*[:\-]?\s*([₹inr\s\d.,]+(?:lpa|lakhs?|lacs?|l)?)/i);
    const expCtcM = cleanText.match(/(?:expected\s*(?:ctc|salary)|ectc)\s*[:\-]?\s*([₹inr\s\d.,]+(?:lpa|lakhs?|lacs?|l)?)/i);
    const noticeM = cleanText.match(/(?:notice\s*period|availability)\s*[:\-]?\s*(immediate(?:\s+joiner)?|\d+\s*(?:days?|months?|mos?|weeks?)|serving\s*notice(?:\s*period)?)/i);
    const notice = noticeM ? parseNoticeDays(noticeM[1]) : (/\bimmediate\s+joiner\b/i.test(cleanText) ? 0 : null);

    let designation = null, company = null;
    if (lines.length >= 2 && !lines[1].toLowerCase().includes(name.toLowerCase()) && !lines[1].includes("@") && lines[1].length <= 95 && !/\d{5}/.test(lines[1])) {
      designation = lines[1];
    }
    const expIdx = lines.findIndex((ln) => /^(?:professional\s+experience|work\s+experience|experience)\b/i.test(ln));
    if (expIdx >= 0 && expIdx + 1 < lines.length) {
      const compClean = lines[expIdx + 1].replace(/\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}.*$/, "").replace(/^[\s|–-]+|[\s|–-]+$/g, "");
      if (compClean && compClean.length <= 80) company = compClean;
      if (!designation && expIdx + 2 < lines.length && lines[expIdx + 2].length <= 80 && !/^[•\-*]/.test(lines[expIdx + 2])) {
        designation = lines[expIdx + 2];
      }
    }

    const locs = extractAllLocations(cleanText);
    const eduSec = cleanText.match(/(?:^|\n)EDUCATION\b([\s\S]*)/i);
    const eduM = (eduSec ? eduSec[1] : cleanText).match(/\b((?:Bachelor|Master|B\.Tech|B\.E\.?|M\.Tech|M\.E\.?|MCA|BCA|MBA|B\.Sc|M\.Sc|PhD)\b[^\n]{0,120})/i);

    return {
      id: "cand_" + Math.random().toString(36).slice(2, 10),
      source: "resume_upload",
      name,
      email: emailM ? emailM[0] : null,
      phone: phoneM ? phoneM[0].replace(/\s+/g, "") : null,
      current_designation: designation,
      current_company: company,
      experience_years: exp,
      current_ctc_lpa: currCtcM ? parseCtcLpa(currCtcM[1]) : null,
      expected_ctc_lpa: expCtcM ? parseCtcLpa(expCtcM[1]) : null,
      notice_period_days: notice,
      current_location: locs[0] || null,
      preferred_locations: locs,
      skills: extractSkillsFromText(cleanText),
      education: eduM ? eduM[1].trim() : null,
      resume_headline: lines[1] ? lines[1].slice(0, 160) : (lines[0] || "").slice(0, 160),
      resume_text: cleanText.slice(0, 50000),
    };
  }

  function stemToken(t) {
    if (t.length > 4 && t.endsWith("ies")) return t.slice(0, -3) + "y";
    if (t.length > 4 && t.endsWith("s") && !t.endsWith("ss")) return t.slice(0, -1);
    return t;
  }

  function tokenize(text) {
    return (String(text || "").toLowerCase().match(/[a-z0-9+#.]{2,}/g) || []).filter((t) => !STOPWORDS.has(t));
  }

  function meaningfulStems(text) {
    const extraStop = new Set(["execute", "perform", "manage", "handle", "work", "hands", "hands-on", "strong", "ability", "independently", "projects", "project", "environment", "environments", "activities", "tools", "looking", "experienced", "consultant"]);
    return tokenize(text).filter((t) => !extraStop.has(t)).map(stemToken);
  }

  function computeTfidfSimilarities(jdText, candTexts) {
    if (!jdText.trim() || !candTexts.length) return candTexts.map(() => 0);
    const docs = [tokenize(jdText), ...candTexts.map(tokenize)];
    const N = docs.length;
    const df = {};
    for (const doc of docs) {
      for (const tok of new Set(doc)) df[tok] = (df[tok] || 0) + 1;
    }
    function vec(tokens) {
      if (!tokens.length) return {};
      const tf = {};
      for (const t of tokens) tf[t] = (tf[t] || 0) + 1;
      const v = {};
      for (const [t, c] of Object.entries(tf)) {
        v[t] = (c / tokens.length) * (Math.log((1 + N) / (1 + df[t])) + 1);
      }
      return v;
    }
    function cos(v1, v2) {
      let dot = 0, n1 = 0, n2 = 0;
      for (const [k, val] of Object.entries(v1)) {
        n1 += val * val;
        if (v2[k]) dot += val * v2[k];
      }
      for (const val of Object.values(v2)) n2 += val * val;
      return (!n1 || !n2) ? 0 : dot / (Math.sqrt(n1) * Math.sqrt(n2));
    }
    const jv = vec(docs[0]);
    return docs.slice(1).map((d) => cos(jv, vec(d)));
  }

  function scoreSkills(required, candSkillsSet, candTextLower) {
    const reqList = deduplicateSkills(required);
    if (!reqList.length) return { score: 100, matched: [], missing: [] };
    const candStems = new Set([
      ...meaningfulStems(candTextLower),
      ...[...candSkillsSet].flatMap((s) => meaningfulStems(s)),
    ]);
    const matched = [], missing = [];
    for (const rawS of required || []) {
      const normS = normalizeSkill(rawS);
      if (!normS || matched.includes(normS) || missing.includes(normS)) continue;
      let ok = candSkillsSet.has(normS);
      if (!ok) {
        for (const v of new Set([String(rawS).trim().toLowerCase(), normS])) {
          if (v && new RegExp(`(?<![a-z0-9_])${escapeRegex(v)}s?(?![a-z0-9_])`).test(candTextLower)) {
            ok = true;
            break;
          }
        }
      }
      if (!ok) {
        const toks = tokenize(normS).filter((t) => !["and", "or", "to", "for", "of", "with", "in", "on", "the"].includes(t)).map(stemToken);
        if (toks.length >= 2 && toks.every((t) => candStems.has(t))) ok = true;
      }
      (ok ? matched : missing).push(normS);
    }
    const tot = matched.length + missing.length;
    return { score: tot ? Math.round((matched.length / tot) * 1000) / 10 : 100, matched, missing };
  }

  function splitCvLines(c) {
    const raw = [];
    if (c.resume_headline) raw.push(c.resume_headline);
    if (c.current_designation) raw.push(c.current_designation + (c.current_company ? ` at ${c.current_company}` : ""));
    if (c.resume_text) raw.push(...c.resume_text.split(/\r?\n/));
    else if (c.skills?.length) raw.push("Skills: " + c.skills.join(", "));
    const seen = new Set(), out = [];
    for (const ln of raw) {
      const s = ln.replace(/^[\s\t•\x7f\-*]+/, "").replace(/\s+/g, " ").trim();
      if (s.length < 6) continue;
      const low = s.toLowerCase();
      if (!seen.has(low)) { seen.add(low); out.push(s); }
    }
    return out;
  }

  function scoreCandidates(job, candidates) {
    const jdCorpus = [job.title, (job.must_have_skills || []).join(" "), (job.nice_to_have_skills || []).join(" "), job.raw_jd].filter(Boolean).join(" ");
    const candTexts = candidates.map((c) => [c.current_designation, c.current_company, c.resume_headline, (c.skills || []).join(" "), c.education, c.resume_text].filter(Boolean).join(" "));
    const sims = computeTfidfSimilarities(jdCorpus, candTexts);
    const w = job.weights || {
      must_have_skills: 0.35, nice_to_have_skills: 0.10, responsibility_alignment: 0.15,
      experience: 0.15, semantic_relevance: 0.15, location: 0.04, notice_period: 0.03, ctc_fit: 0.03,
    };
    const responsibilities = (job.responsibilities && job.responsibilities.length) ? job.responsibilities : extractJdResponsibilities(job.raw_jd || "", job.title);

    const results = candidates.map((candidate, idx) => {
      const candTextLower = candTexts[idx].toLowerCase();
      const candSkillsSet = new Set([...deduplicateSkills(candidate.skills || []), ...extractSkillsFromText(candTextLower)]);
      const mustRes = scoreSkills(job.must_have_skills || [], candSkillsSet, candTextLower);
      const niceRes = scoreSkills(job.nice_to_have_skills || [], candSkillsSet, candTextLower);

      // Responsibilities & CV evidence
      const cvLines = splitCvLines(candidate);
      const cvLineMeta = cvLines.map((ln) => ({ ln, stems: new Set(meaningfulStems(ln)), low: ln.toLowerCase() }));
      const allCvStems = new Set(meaningfulStems(candTextLower));
      const jdEvidence = [];

      for (const s of mustRes.matched) {
        const sStems = meaningfulStems(s);
        const proof = [];
        for (const m of cvLineMeta) {
          if (m.low.includes(s) || (sStems.length && sStems.every((t) => m.stems.has(t)))) {
            proof.push(m.ln.slice(0, 200));
            if (proof.length >= 2) break;
          }
        }
        jdEvidence.push({ requirement: s, category: "skill", status: "matched", score: 100, evidence: proof });
      }
      for (const s of mustRes.missing) {
        jdEvidence.push({ requirement: s, category: "skill", status: "missing", score: 0, evidence: [] });
      }

      const respScores = [];
      for (const req of responsibilities) {
        const reqStems = [...new Set(meaningfulStems(req))];
        if (!reqStems.length) continue;
        const globalOverlap = reqStems.filter((t) => allCvStems.has(t)).length / reqStems.length;
        const lineMatches = cvLineMeta
          .map((m) => ({ ratio: reqStems.filter((t) => m.stems.has(t)).length / reqStems.length, ln: m.ln.slice(0, 220) }))
          .filter((x) => x.ratio > 0)
          .sort((a, b) => b.ratio - a.ratio);
        const bestRatio = lineMatches.length ? lineMatches[0].ratio : 0;
        const rScore = Math.round(Math.min(100, (0.6 * globalOverlap + 0.4 * bestRatio) * 115) * 10) / 10;
        const status = rScore >= 65 ? "matched" : rScore >= 35 ? "partial" : "missing";
        respScores.push(rScore);
        jdEvidence.push({ requirement: req, category: "responsibility", status, score: rScore, evidence: lineMatches.slice(0, 2).map((x) => x.ln) });
      }
      const respScore = respScores.length ? Math.round((respScores.reduce((a, b) => a + b, 0) / respScores.length) * 10) / 10 : 100;

      // Experience
      let expScore = 50, expReason = null, expRisk = "Total experience not mentioned in profile";
      if (candidate.experience_years !== null && candidate.experience_years !== undefined) {
        const e = candidate.experience_years, minE = job.min_experience_years ?? 0, maxE = job.max_experience_years ?? 20;
        expRisk = null;
        if (e >= minE && e <= maxE) { expScore = 100; expReason = `Experience ${e.toFixed(1)} yrs fits ${minE}-${maxE} yrs target`; }
        else if (e < minE) {
          const gap = minE - e;
          expScore = gap <= 1 ? 78 : Math.max(10, Math.round((75 - gap * 20) * 10) / 10);
          expRisk = `Below minimum experience (${e.toFixed(1)} vs ${minE}+ yrs)`;
        } else {
          const ex = e - maxE;
          expScore = ex <= 2 ? 85 : Math.max(50, Math.round((85 - (ex - 2) * 8) * 10) / 10);
          if (ex > 2) expRisk = `Potentially overqualified (${e.toFixed(1)} vs ${maxE} yrs max)`;
        }
      }

      // Location
      let locScore = 100, locReason = null, locRisk = null;
      if (job.preferred_locations && job.preferred_locations.length) {
        const targets = new Set(job.preferred_locations.map(normalizeLocation));
        const curr = normalizeLocation(candidate.current_location || "");
        const prefs = (candidate.preferred_locations || []).map(normalizeLocation);
        if (curr && targets.has(curr)) { locScore = 100; locReason = `Currently in ${candidate.current_location}`; }
        else if (prefs.some((p) => targets.has(p))) { locScore = 90; locReason = `Open to relocating (${candidate.preferred_locations.join(", ")})`; }
        else if (job.remote_allowed && (prefs.includes("remote") || !curr)) { locScore = 95; locReason = "Remote-compatible profile"; }
        else if (job.remote_allowed) { locScore = 75; locReason = "Remote role (different current city)"; }
        else if (!curr && !prefs.length) { locScore = 55; locRisk = "Location not specified"; }
        else { locScore = 30; locRisk = `Location mismatch (${candidate.current_location || "Unknown"})`; }
      }

      // Notice
      let noticeScore = 55, noticeReason = null, noticeRisk = "Notice period not specified";
      if (candidate.notice_period_days !== null && candidate.notice_period_days !== undefined) {
        const nd = candidate.notice_period_days;
        noticeRisk = null;
        if (nd === 0) { noticeScore = 100; noticeReason = "Immediate joiner"; }
        else if (job.max_notice_days !== null && job.max_notice_days !== undefined) {
          if (nd <= job.max_notice_days) { noticeScore = 100; noticeReason = `Notice (${nd}d) meets ${job.max_notice_days}d limit`; }
          else { noticeScore = nd - job.max_notice_days <= 15 ? 65 : Math.max(15, 55 - (nd - job.max_notice_days) * 0.7); noticeRisk = `Notice (${nd}d) exceeds ${job.max_notice_days}d limit`; }
        } else {
          noticeScore = nd <= 30 ? 95 : nd <= 60 ? 70 : 40;
        }
      }

      // CTC
      let ctcScore = 100, ctcReason = null, ctcRisk = null;
      if (job.max_ctc_lpa !== null && job.max_ctc_lpa !== undefined) {
        const est = candidate.expected_ctc_lpa ?? (candidate.current_ctc_lpa != null ? Math.round(candidate.current_ctc_lpa * 12.5) / 10 : null);
        if (est === null) { ctcScore = 60; ctcRisk = "CTC expectation not disclosed"; }
        else if (est <= job.max_ctc_lpa) { ctcScore = 100; ctcReason = `CTC (~${est} LPA) within ${job.max_ctc_lpa} LPA budget`; }
        else {
          const ratio = (est - job.max_ctc_lpa) / Math.max(job.max_ctc_lpa, 1);
          ctcScore = ratio <= 0.15 ? 65 : Math.max(15, Math.round((60 - ratio * 100) * 10) / 10);
          ctcRisk = `Expected CTC (${est} LPA) exceeds ${job.max_ctc_lpa} LPA budget`;
        }
      }

      const semanticScore = Math.round(Math.min(100, sims[idx] * 190) * 10) / 10;
      const parts = [
        [(job.must_have_skills || []).length ? w.must_have_skills : 0, mustRes.score],
        [(job.nice_to_have_skills || []).length ? w.nice_to_have_skills : 0, niceRes.score],
        [responsibilities.length ? (w.responsibility_alignment ?? 0.15) : 0, respScore],
        [w.experience, expScore],
        [w.semantic_relevance, semanticScore],
        [(job.preferred_locations || []).length ? w.location : 0, locScore],
        [w.notice_period, noticeScore],
        [job.max_ctc_lpa != null ? w.ctc_fit : 0, ctcScore],
      ];
      const totW = parts.reduce((a, [wt]) => a + wt, 0);
      const detScore = totW > 0 ? Math.round((parts.reduce((a, [wt, val]) => a + wt * val, 0) / totW) * 10) / 10 : semanticScore;

      let autoDecision = detScore >= (job.select_threshold ?? 70) ? "selected" : detScore >= (job.consider_threshold ?? 48) ? "consider" : "rejected";
      if ((job.must_have_skills || []).length && mustRes.matched.length / deduplicateSkills(job.must_have_skills).length < 0.45 && autoDecision === "selected") {
        autoDecision = "consider";
      }

      const matchReasons = [];
      if (mustRes.matched.length) matchReasons.push(`Matches ${mustRes.matched.length}/${mustRes.matched.length + mustRes.missing.length} core skills: ${mustRes.matched.slice(0, 5).join(", ")}`);
      if (responsibilities.length) matchReasons.push(`Full-CV JD responsibility alignment: ${respScore}%`);
      for (const r of [expReason, locReason, noticeReason, ctcReason]) if (r) matchReasons.push(r);

      const riskFlags = [];
      if (mustRes.missing.length) riskFlags.push(`Missing required skills: ${mustRes.missing.slice(0, 5).join(", ")}`);
      for (const rk of [expRisk, locRisk, noticeRisk, ctcRisk]) if (rk) riskFlags.push(rk);

      return {
        candidate_id: candidate.id,
        job_id: job.id,
        candidate,
        deterministic_score: detScore,
        final_score: detScore,
        auto_decision: autoDecision,
        recruiter_decision: null,
        effective_decision: autoDecision,
        matched_must_have: mustRes.matched,
        missing_must_have: mustRes.missing,
        matched_nice_to_have: niceRes.matched,
        breakdown: {
          must_have_score: mustRes.score,
          nice_to_have_score: niceRes.score,
          responsibility_score: respScore,
          experience_score: expScore,
          semantic_score: semanticScore,
          location_score: locScore,
          notice_period_score: noticeScore,
          ctc_score: ctcScore,
        },
        match_reasons: matchReasons,
        risk_flags: riskFlags,
        jd_evidence: jdEvidence,
        recruiter_notes: "",
        ai_evaluation: null,
      };
    });

    results.sort((a, b) => b.final_score - a.final_score);
    return results;
  }

  function mapNaukriRowToCandidate(row, idx) {
    const pick = (patterns) => {
      for (const [k, v] of Object.entries(row)) {
        const nk = k.toLowerCase().replace(/[_\-]+/g, " ").trim();
        if (patterns.some((p) => nk === p || nk.includes(p)) && String(v ?? "").trim()) return String(v).trim();
      }
      return "";
    };
    const name = pick(["candidate name", "full name", "name"]) || `Naukri Candidate #${idx + 1}`;
    const headline = pick(["resume headline", "headline", "profile summary"]) || null;
    const desig = pick(["current designation", "designation", "current role"]) || null;
    const summaryText = pick(["resume text", "summary"]) || null;
    const skillsRaw = pick(["key skills", "technical skills", "skills"]);
    const extra = [headline, desig, summaryText].filter(Boolean).join(" ");
    const skills = deduplicateSkills([...skillsRaw.split(/[,;|/\n•]+/), ...extractSkillsFromText(extra)]);
    const prefRaw = pick(["preferred location", "preferred locations"]);

    return {
      id: "cand_" + Math.random().toString(36).slice(2, 10),
      source: "naukri_export",
      naukri_profile_id: pick(["naukri id", "profile id", "resdex id"]) || null,
      naukri_profile_url: pick(["profile url", "naukri url", "naukri profile link"]) || null,
      name,
      email: pick(["email"]) || null,
      phone: pick(["mobile", "phone", "contact"]) || null,
      current_designation: desig,
      current_company: pick(["current company", "company", "employer"]) || null,
      experience_years: parseExperienceYears(pick(["total experience", "experience", "exp"])),
      current_ctc_lpa: parseCtcLpa(pick(["current ctc", "current salary", "annual salary", "ctc"])),
      expected_ctc_lpa: parseCtcLpa(pick(["expected ctc", "expected salary"])),
      notice_period_days: parseNoticeDays(pick(["notice period", "notice", "availability"])),
      current_location: pick(["current location", "location", "city"]) || null,
      preferred_locations: prefRaw ? prefRaw.split(/[,;|/]+/).map((s) => s.trim()).filter(Boolean) : [],
      skills,
      education: pick(["education", "qualification", "degree"]) || null,
      resume_headline: headline,
      resume_text: summaryText,
    };
  }

  const SAMPLE_JD_TEMPLATES = [
    {
      id: "m365_migration",
      title: "Microsoft 365 Migration Consultant",
      raw_jd:
        "Kaara Info Systems\nMicrosoft 365 Migration Consultant\nExperience: 8-12 Years\nLocation: Remote\n\nRequired Skills:\n" +
        "- Microsoft 365 / Office 365 Administration\n- Quest Migration Manager / Quest ODM\n- Tenant-to-Tenant Migration\n" +
        "- Exchange Online and Hybrid Exchange\n- SharePoint, OneDrive and Teams Migration\n- Active Directory and Microsoft Entra ID\n- PowerShell scripting\n\nGood to Have:\n- AvePoint, ShareGate, Cloudiway and Microsoft Purview\n",
    },
    {
      id: "python_fastapi",
      title: "Senior Python / FastAPI Backend Engineer",
      raw_jd:
        "Role: Senior Python / FastAPI Backend Engineer\nLocation: Bengaluru (Hybrid / Remote flexible)\nExperience: 3 - 7 years\nBudget / CTC: Up to 26 LPA\nNotice Period: Immediate to 30 Days\n\nRequired Skills:\n" +
        "- Python, FastAPI, REST APIs, PostgreSQL, Redis, Docker, Microservices, AWS, CI/CD, Pytest\n\nGood to Have:\n- Kubernetes, Kafka, Generative AI / LLM, RAG\n",
    },
    {
      id: "fullstack_react_node",
      title: "Full-Stack React + TypeScript + Node.js Developer",
      raw_jd:
        "Role: Full-Stack React + TypeScript + Node.js Developer\nLocation: Pune, Bengaluru (Hybrid)\nExperience: 3 - 6 years\nCTC: 16 - 24 LPA\nNotice Period: Up to 30 Days\n\nMust Have:\n- React, TypeScript, Node.js, PostgreSQL, REST APIs, Tailwind CSS, Docker, AWS\n\nPreferred:\n- Next.js, GraphQL, Redis, CI/CD\n",
    },
  ];

  const SAMPLE_NAUKRI_PROFILES = [
    {
      id: "sample_1", source: "sample_naukri", name: "Vivek Khurana", email: "vivek.khurana@samplemail.in", phone: "+91-9800011122",
      current_designation: "Lead Consultant / Active Directory & M365 Migration", current_company: "Genpact Pvt. Ltd.",
      experience_years: 10.0, current_ctc_lpa: 24.0, expected_ctc_lpa: 29.0, notice_period_days: 30,
      current_location: "Gurugram", preferred_locations: ["Gurugram", "Noida", "Remote"],
      skills: ["microsoft 365", "quest migration manager", "quest odm", "tenant-to-tenant migration", "active directory", "entra id", "azure ad connect", "exchange online", "sharepoint online", "onedrive", "microsoft teams", "powershell", "domain consolidation", "admt"],
      resume_headline: "10+ yrs Active Directory cross-forest migrations, domain consolidation, M365 tenant-to-tenant migrations using Quest Migration Manager, ODM, and PowerShell",
      resume_text: "10+ years IT Infrastructure Engineer specializing in Microsoft 365 tenant-to-tenant migrations, Exchange Online, SharePoint, OneDrive, Microsoft Teams migrations, Quest Migration Manager, Quest ODM, ADMT, Azure AD Connect, Entra ID, Active Directory cross-forest migration, domain consolidation, and PowerShell automation.",
    },
    {
      id: "sample_2", source: "sample_naukri", name: "Aarav Sharma", email: "aarav.sharma@samplemail.in", phone: "+91-9876543210",
      current_designation: "Senior Python Backend Engineer", current_company: "PayFlow Systems",
      experience_years: 5.4, current_ctc_lpa: 21.0, expected_ctc_lpa: 26.0, notice_period_days: 30,
      current_location: "Bengaluru", preferred_locations: ["Bengaluru", "Remote"],
      skills: ["python", "fastapi", "postgresql", "docker", "kubernetes", "aws", "redis", "rest apis", "microservices", "pytest", "ci/cd"],
      resume_headline: "5.4 yrs Python/FastAPI backend architect building high-throughput fintech microservices on AWS & PostgreSQL",
      resume_text: "5.4 years building Python FastAPI microservices, REST APIs, PostgreSQL, Redis caching, Docker, Kubernetes, AWS, Pytest, and CI/CD pipelines.",
    },
    {
      id: "sample_3", source: "sample_naukri", name: "Priya Nair", email: "priya.nair@samplemail.in", phone: "+91-9811122334",
      current_designation: "Software Engineer II (Python)", current_company: "CloudPulse Analytics",
      experience_years: 4.0, current_ctc_lpa: 15.5, expected_ctc_lpa: 20.0, notice_period_days: 0,
      current_location: "Bengaluru", preferred_locations: ["Bengaluru", "Pune", "Hyderabad"],
      skills: ["python", "fastapi", "django", "postgresql", "docker", "redis", "pytest", "ci/cd"],
      resume_headline: "Immediate joiner Python & FastAPI engineer experienced in event-driven APIs, PostgreSQL tuning, and Docker",
      resume_text: "Immediate joiner with 4 years in Python, FastAPI, Django, PostgreSQL, Docker, Redis, Pytest, and CI/CD.",
    },
    {
      id: "sample_4", source: "sample_naukri", name: "Rohan Kulkarni", email: "rohan.kulkarni@samplemail.in", phone: "+91-9922334455",
      current_designation: "Full Stack Engineer", current_company: "ShopSwift Commerce",
      experience_years: 4.5, current_ctc_lpa: 17.0, expected_ctc_lpa: 22.0, notice_period_days: 15,
      current_location: "Pune", preferred_locations: ["Pune", "Bengaluru", "Hybrid"],
      skills: ["react", "typescript", "node.js", "next.js", "postgresql", "tailwind css", "docker", "aws", "rest apis"],
      resume_headline: "Full Stack React + TypeScript + Node.js developer with production AWS & PostgreSQL e-commerce experience",
      resume_text: "4.5 years Full Stack React, TypeScript, Node.js, Next.js, PostgreSQL, Tailwind CSS, Docker, AWS, REST APIs.",
    },
    {
      id: "sample_5", source: "sample_naukri", name: "Ananya Iyer", email: "ananya.iyer@samplemail.in", phone: "+91-9740011223",
      current_designation: "Applied AI / GenAI Engineer", current_company: "NeuroScale Labs",
      experience_years: 3.8, current_ctc_lpa: 19.0, expected_ctc_lpa: 25.0, notice_period_days: 30,
      current_location: "Bengaluru", preferred_locations: ["Bengaluru", "Remote"],
      skills: ["python", "fastapi", "generative ai", "llm", "rag", "langchain", "pytorch", "docker", "elasticsearch"],
      resume_headline: "GenAI & Python engineer building production RAG pipelines, LLM agents, and FastAPI inference services",
      resume_text: "3.8 years Applied AI engineer delivering Python FastAPI RAG pipelines, LLM agents, LangChain, PyTorch, Docker, Elasticsearch.",
    },
    {
      id: "sample_6", source: "sample_naukri", name: "Sneha Reddy", email: "sneha.reddy@samplemail.in", phone: "+91-9849012345",
      current_designation: "Python & Data Engineer", current_company: "InsightGrid",
      experience_years: 5.0, current_ctc_lpa: 18.0, expected_ctc_lpa: 23.0, notice_period_days: 15,
      current_location: "Hyderabad", preferred_locations: ["Hyderabad", "Bengaluru"],
      skills: ["python", "pyspark", "sql", "airflow", "snowflake", "aws", "fastapi", "postgresql", "docker"],
      resume_headline: "Serving notice period (15 days left) | Python, PySpark, AWS & PostgreSQL data platform engineer",
      resume_text: "5 years Python, PySpark, SQL, Airflow, Snowflake, AWS, FastAPI, PostgreSQL, Docker.",
    },
  ];

  global.NaukriEngine = {
    parseJobDescription,
    parseResumeText,
    scoreCandidates,
    mapNaukriRowToCandidate,
    SAMPLE_JD_TEMPLATES,
    SAMPLE_NAUKRI_PROFILES,
    deduplicateSkills,
    extractSkillsFromText,
  };
})(window);
