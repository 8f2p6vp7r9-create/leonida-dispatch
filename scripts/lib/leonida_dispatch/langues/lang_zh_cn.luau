-- Generated loader. Edit locales/*.json and rebuild.
local result = { exact = {}, prefixes = {}, suffixes = {}, other = {}, fragments = {} }
local part = require("leonida_dispatch/langues/lang_zh_cn_part_1")
for key, value in pairs(part.exact) do result.exact[key] = value end
for key, value in pairs(part.prefixes) do result.prefixes[key] = value end
for key, value in pairs(part.suffixes) do result.suffixes[key] = value end
for _, value in ipairs(part.other) do table.insert(result.other, value) end
for _, value in ipairs(part.fragments) do table.insert(result.fragments, value) end
local part = require("leonida_dispatch/langues/lang_zh_cn_part_2")
for key, value in pairs(part.exact) do result.exact[key] = value end
for key, value in pairs(part.prefixes) do result.prefixes[key] = value end
for key, value in pairs(part.suffixes) do result.suffixes[key] = value end
for _, value in ipairs(part.other) do table.insert(result.other, value) end
for _, value in ipairs(part.fragments) do table.insert(result.fragments, value) end
return result
