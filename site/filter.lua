-- Adapts the docs, written for GitHub, to the site.

-- Points each relative link where it leads from the site: a doc the site renders to its page
-- there, and any other file in the repository to its page on GitHub. Browsers resolve the `../`
-- in the GitHub URLs.
local repo = "https://github.com/max-sixty/sparkjoy"
local pages = {
  ["when-to-compact.md"] = "./",
  ["cost-model.md"] = "cost-model.html",
  ["../README.md"] = repo,
}

function Link(link)
  local target = link.target
  if target:match("^%a[%w+.-]*:") or target:match("^#") then
    return nil
  end
  local path, fragment = target:match("^([^#]*)(.*)$")
  link.target = (pages[path] or repo .. "/blob/main/docs/" .. path) .. fragment
  return link
end

-- Keeps inline maths on one line with the word right after it when that word starts with
-- punctuation, since KaTeX's output otherwise lets a line start with the comma that follows a
-- formula.
function Inlines(inlines)
  for i = #inlines - 1, 1, -1 do
    local formula, after = inlines[i], inlines[i + 1]
    if formula.t == "Math" and after.t == "Str" and after.text:match("^%p") then
      inlines[i] = pandoc.Span({ formula, after }, { class = "nowrap" })
      inlines:remove(i + 1)
    end
  end
  return inlines
end
