-- Adapts the docs, written for GitHub, to the site.

-- Points each relative link where it leads from the site: a doc the site renders to its page
-- there, and any other file in the repository to its page on GitHub. Paths are relative to
-- docs/, as on GitHub.
local repo = "https://github.com/max-sixty/sparkjoy"
local pages = {
  ["docs/when-to-compact.md"] = "./",
  ["docs/cost-model.md"] = "cost-model.html",
}

-- "../evals/README.md" from docs/ -> "evals/README.md"
local function from_root(path)
  local parts = {}
  for part in ("docs/" .. path):gmatch("[^/]+") do
    if part == ".." then
      table.remove(parts)
    elseif part ~= "." then
      table.insert(parts, part)
    end
  end
  return table.concat(parts, "/")
end

function Link(link)
  local target = link.target
  if target:match("^%a[%w+.-]*:") or target:match("^#") then
    return nil
  end
  local path, fragment = target:match("^([^#]*)(.*)$")
  local file = from_root(path)
  if pages[file] then
    link.target = pages[file] .. fragment
  elseif file == "README.md" then
    link.target = repo .. fragment
  else
    link.target = repo .. "/blob/main/" .. file .. fragment
  end
  return link
end

-- Keeps inline maths on one line with the punctuation right after it, since KaTeX's output
-- otherwise lets a line start with the comma that follows a formula.
function Inlines(inlines)
  for i = #inlines - 1, 1, -1 do
    local formula, after = inlines[i], inlines[i + 1]
    if formula.t == "Math" and after.t == "Str" then
      local punctuation, rest = after.text:match("^(%p+)(.*)$")
      if punctuation then
        inlines[i] = pandoc.Span({ formula, pandoc.Str(punctuation) }, { class = "nowrap" })
        if rest == "" then
          inlines:remove(i + 1)
        else
          inlines[i + 1] = pandoc.Str(rest)
        end
      end
    end
  end
  return inlines
end
