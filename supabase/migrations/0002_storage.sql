-- Private bucket for uploads. No policies are added, so only server code (secret key) can read or write.
insert into storage.buckets (id, name, public, file_size_limit)
values ('student-files', 'student-files', false, 10485760)
on conflict (id) do nothing;
