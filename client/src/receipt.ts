export function fileUrl(file: File): Promise<string> {
  if (file.size > 2900000) throw Error("Choose a receipt smaller than 2.9 MB.");
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(Error("Could not read receipt."));
    reader.readAsDataURL(file);
  });
}
